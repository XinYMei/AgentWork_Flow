from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

import api_backend
import workflow_config


CODE_STAGE_REQUIRES_CLAUDE_CLI = "failed_code_stage_requires_claude_cli"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Codex CLI or Claude Code CLI for a workflow task."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in ("codex-plan", "codex-review", "claude-implement", "claude-fix"):
        sub = subparsers.add_parser(name)
        sub.add_argument("task_dir", type=Path, help="Task directory under workflow/tasks.")
        sub.add_argument("--code-root", type=Path, help="Override code root path.")
        sub.add_argument("--workspace-root", type=Path, help="Override workspace root path.")
        sub.add_argument("--config", type=Path, help="Optional workflow config JSON.")
        sub.add_argument(
            "--agent-backend",
            choices=("cli", "api", "auto"),
            help="Override config backend selection.",
        )
        sub.add_argument(
            "--api-fallback-enabled",
            action="store_true",
            default=None,
            help="Enable API fallback when CLI document stages fail.",
        )
        sub.add_argument("--codex-bin", help="Override config Codex CLI executable.")
        sub.add_argument("--claude-bin", help="Override config Claude Code CLI executable.")
        sub.add_argument("--codex-model", help="Override config Codex model.")
        sub.add_argument(
            "--codex-reasoning-effort",
            help="Override config Codex reasoning effort.",
        )
        sub.add_argument("--claude-model", help="Override config Claude Code model.")
        sub.add_argument("--claude-effort", help="Override config Claude effort.")
        sub.add_argument("--openai-api-model", help="Override config OpenAI API model.")
        sub.add_argument(
            "--openai-api-reasoning-effort",
            help="Override config OpenAI API reasoning effort.",
        )
        sub.add_argument(
            "--openai-api-timeout-seconds",
            type=int,
            help="Override config OpenAI API timeout.",
        )
        sub.add_argument(
            "--openai-api-max-output-tokens",
            type=int,
            help="Override config OpenAI API max output tokens.",
        )
        sub.add_argument(
            "--agent-cli-timeout-seconds",
            type=int,
            help="Override config Codex/Claude CLI subprocess timeout.",
        )
        sub.add_argument(
            "--dry-run",
            action="store_true",
            help="Write prompt/artifacts but do not invoke the CLI command.",
        )

    return parser.parse_args()


def bool_cli_value(value: bool | None) -> bool | None:
    return value


def infer_workspace_root(cli_value: Path | None) -> Path:
    if cli_value:
        return cli_value.resolve()
    return Path(__file__).resolve().parents[2]


def infer_code_root(task_dir: Path, cli_value: Path | None) -> Path:
    if cli_value:
        return cli_value.resolve()

    task_md = task_dir / "TASK.md"
    if not task_md.exists():
        raise FileNotFoundError(f"TASK.md not found: {task_md}")

    text = task_md.read_text(encoding="utf-8")
    match = re.search(r"- 目标代码根目录：`([^`]+)`", text)
    if not match:
        raise ValueError(f"Could not infer code root from: {task_md}")
    return Path(match.group(1)).resolve()


def ensure_task_paths(task_dir: Path) -> Path:
    task_dir = task_dir.resolve()
    if not task_dir.exists():
        raise FileNotFoundError(f"Task directory not found: {task_dir}")
    return task_dir


def write_artifact(task_dir: Path, name: str, content: str) -> Path:
    artifact_dir = task_dir / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / name
    path.write_text(content, encoding="utf-8")
    return path


def add_dir_args(workspace_root: Path, code_root: Path) -> list[str]:
    if code_root == workspace_root:
        return []
    return ["--add-dir", str(code_root)]


def wrap_script_invocation(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix == ".ps1":
        return [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(path),
        ]
    return [str(path)]


def resolve_cli_invocation(command_name_or_path: str) -> list[str]:
    direct_path = Path(command_name_or_path)
    if direct_path.exists():
        return wrap_script_invocation(direct_path.resolve())

    found = shutil.which(command_name_or_path)
    if found:
        return wrap_script_invocation(Path(found).resolve())

    if os.name == "nt":
        probe = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-Command '{command_name_or_path}' -ErrorAction Stop).Path",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        resolved = probe.stdout.strip()
        if probe.returncode == 0 and resolved:
            return wrap_script_invocation(Path(resolved).resolve())

    raise FileNotFoundError(
        f"Unable to resolve CLI command: {command_name_or_path}. "
        "If this is a PowerShell wrapper script, pass its full .ps1 path or ensure Get-Command can find it."
    )


def run_subprocess(
    command: list[str],
    *,
    cwd: Path,
    stdin_text: str,
    stdout_log: Path,
    stderr_log: Path,
    dry_run: bool,
    timeout_seconds: int,
) -> None:
    if dry_run:
        stdout_log.write_text("[DRY RUN]\n" + " ".join(command), encoding="utf-8")
        stderr_log.write_text("", encoding="utf-8")
        return

    try:
        completed = subprocess.run(
            command,
            input=stdin_text,
            text=True,
            capture_output=True,
            cwd=str(cwd),
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        stdout_log.write_text(exc.stdout or "", encoding="utf-8")
        stderr_log.write_text(
            f"CLI timed out after {timeout_seconds} seconds: {' '.join(command)}\n"
            + (exc.stderr or ""),
            encoding="utf-8",
        )
        raise RuntimeError(
            f"CLI timed out after {timeout_seconds} seconds: {' '.join(command)}\n"
            f"stdout log: {stdout_log}\n"
            f"stderr log: {stderr_log}"
        ) from exc
    stdout_log.write_text(completed.stdout or "", encoding="utf-8")
    stderr_log.write_text(completed.stderr or "", encoding="utf-8")

    if completed.returncode != 0:
        raise RuntimeError(
            f"CLI exited with code {completed.returncode}: {' '.join(command)}\n"
            f"stdout log: {stdout_log}\n"
            f"stderr log: {stderr_log}"
        )


def api_supported_stage(agent: str) -> bool:
    return agent == "codex"


def extract_fix_packet_from_review(review_text: str) -> str | None:
    patterns = (
        r"(?ms)^# Claude Code 修复包\s*$.*",
        r"(?ms)^## Claude Code 修复包\s*$.*",
        r"(?ms)^## 8\. Claude Code 修复包\s*$.*",
        r"(?ms)^## 修复包\s*$.*",
    )
    for pattern in patterns:
        match = re.search(pattern, review_text)
        if match:
            return match.group(0).strip() + "\n"
    return None


def build_api_review_prompt(prompt: str, fix_packet_path: Path) -> str:
    return (
        prompt
        + "\nAPI 后端补充要求：\n"
        + f"- 你不能直接写文件；如果状态为 `需修改`，必须在复审报告末尾附加完整章节 `## 8. Claude Code 修复包`。\n"
        + f"- 该章节必须可直接写入 `{fix_packet_path}`，内容必须具体到文件、函数、条件分支、预期行为和完成标准。\n"
        + "- 如果状态为 `通过` 或 `阻断`，不要附加修复包章节。\n"
    )


def review_requests_changes(review_text: str) -> bool:
    match = re.search(r"-\s*状态\s*[：:]\s*`?([^`\n]+)`?", review_text)
    return bool(match and "需修改" in match.group(1))


def build_codex_plan_prompt(task_dir: Path, code_root: Path) -> str:
    return f"""你现在是在自动化工作流中运行的 Codex CLI。

任务目录：`{task_dir}`
代码根目录：`{code_root}`

请完成以下动作：
1. 读取 `TASK.md`
2. 读取 `input/00_requirement.md`
3. 读取 `input/01_codebase_snapshot.md`
4. 读取代码根目录下与你判断最相关的 `.m` / `.mlx` / 配套脚本
5. 产出 `handoff/10_codex_execution_plan.md` 的完整最终内容

硬性要求：
- 只返回最终 Markdown 文档内容，不要加解释，不要加代码围栏
- 第一行必须是 `# Codex 执行计划`
- 明确列出必改文件、可选辅助改动、禁止改动范围
- 执行步骤必须可直接交给 Claude Code CLI 执行
- 默认轮次上限由任务文档给出；若风险较高，要在风险与边界条件里明确写出
"""


def build_codex_review_prompt(task_dir: Path, code_root: Path) -> str:
    fix_packet_path = task_dir / "handoff/50_claude_fix_packet.md"
    return f"""你现在是在自动化工作流中运行的 Codex CLI。

任务目录：`{task_dir}`
代码根目录：`{code_root}`

请完成以下动作：
1. 读取 `TASK.md`
2. 读取 `input/00_requirement.md`
3. 读取 `handoff/10_codex_execution_plan.md`
4. 读取 `handoff/20_claude_implementation_packet.md`
5. 读取 `reports/30_matlab_check_report.md`
6. 读取本轮实际改动代码（优先依据 implementation packet 中“实际改动文件”）
7. 产出 `reports/40_codex_review_report.md` 的完整最终内容

硬性要求：
- 只返回最终 Markdown 文档内容，不要加解释，不要加代码围栏
- 第一行必须是 `# Codex 复审报告`
- 结论中的状态必须明确写成且只能写成 `通过`、`需修改`、`阻断` 三者之一
- 发现的问题必须具体到文件、函数和行为
- 若状态为 `需修改`，必须同时更新 `{fix_packet_path}`，把修复动作写到具体文件、函数、条件分支和预期行为
- 若状态为 `通过`，不得留下需要 Claude Code 继续执行的修复项
- 若已经达到任务文档中的最大自动迭代轮次，且仍不能通过，状态必须写成 `阻断`
"""


def build_claude_implement_prompt(task_dir: Path, code_root: Path) -> str:
    report_path = task_dir / "reports/30_matlab_check_report.md"
    packet_path = task_dir / "handoff/20_claude_implementation_packet.md"
    return f"""你现在是在自动化工作流中运行的 Claude Code CLI。

任务目录：`{task_dir}`
代码根目录：`{code_root}`

必须执行：
1. 读取 `TASK.md`
2. 读取 `input/00_requirement.md`
3. 读取 `input/01_codebase_snapshot.md`
4. 读取 `handoff/10_codex_execution_plan.md`
5. 读取 `handoff/20_claude_implementation_packet.md`
6. 仅实现执行计划中明确批准的改动
7. 更新 `{packet_path}` 中的“实际改动文件 / 与计划不一致之处 / 阻塞项 / 自测说明”
8. 完成后执行 MATLAB 静态检查

MATLAB 静态检查策略：
- 若当前 session 可用 MATLAB MCP，只允许尝试 1 次
- 若 MATLAB MCP 调用失败、超时或无结果，立即回退到本地脚本
- 本地脚本命令必须只针对本轮实际改动的 `.m` 文件，例如：
  `python workflow/scripts/run_matlab_check.py "C:\\path\\to\\changed1.m" "C:\\path\\to\\changed2.m" --output "{report_path}"`
- 禁止默认扫描整个代码根目录
- 若无 MATLAB MCP 且本地 MATLAB 不可用，必须把阻塞写入 `{packet_path}`，并停止宣称完成

输出要求：
- 直接修改工作区文件
- 最终只打印简短总结
"""


def build_claude_fix_prompt(task_dir: Path, code_root: Path) -> str:
    report_path = task_dir / "reports/30_matlab_check_report.md"
    impl_packet = task_dir / "handoff/20_claude_implementation_packet.md"
    return f"""你现在是在自动化工作流中运行的 Claude Code CLI。

任务目录：`{task_dir}`
代码根目录：`{code_root}`

必须执行：
1. 读取 `TASK.md`
2. 读取 `reports/40_codex_review_report.md`
3. 读取 `handoff/50_claude_fix_packet.md`
4. 只修复 fix packet 中列出的范围内问题
5. 在 `{impl_packet}` 末尾追加本轮改动记录
6. 完成后重新执行 MATLAB 静态检查

MATLAB 静态检查策略：
- 若当前 session 可用 MATLAB MCP，只允许尝试 1 次
- 若 MATLAB MCP 调用失败、超时或无结果，立即回退到本地脚本
- 本地脚本命令必须只针对本轮实际改动的 `.m` 文件，例如：
  `python workflow/scripts/run_matlab_check.py "C:\\path\\to\\changed1.m" "C:\\path\\to\\changed2.m" --output "{report_path}"`
- 禁止默认扫描整个代码根目录
- 若无 MATLAB MCP 且本地 MATLAB 不可用，必须把阻塞写入 `{impl_packet}`，并停止宣称完成

输出要求：
- 直接修改工作区文件
- 最终只打印简短总结
"""


def run_codex(
    task_dir: Path,
    workspace_root: Path,
    code_root: Path,
    cli_bin: str,
    mode: str,
    dry_run: bool,
    *,
    model: str = "gpt-5.4",
    reasoning_effort: str = "high",
    agent_backend: str = "cli",
    api_fallback_enabled: bool = True,
    openai_api_model: str = "gpt-5.4",
    openai_api_reasoning_effort: str = "high",
    openai_api_timeout_seconds: int = 600,
    openai_api_max_output_tokens: int = 12000,
    cli_timeout_seconds: int = 1800,
) -> dict[str, object]:
    if mode == "plan":
        prompt = build_codex_plan_prompt(task_dir, code_root)
        output_file = task_dir / "handoff/10_codex_execution_plan.md"
        prefix = "codex_plan"
        api_prompt = prompt
    else:
        prompt = build_codex_review_prompt(task_dir, code_root)
        output_file = task_dir / "reports/40_codex_review_report.md"
        prefix = "codex_review"
        api_prompt = build_api_review_prompt(
            prompt, task_dir / "handoff/50_claude_fix_packet.md"
        )

    write_artifact(task_dir, f"{prefix}_prompt.md", prompt)
    stdout_log = task_dir / "artifacts" / f"{prefix}_stdout.txt"
    stderr_log = task_dir / "artifacts" / f"{prefix}_stderr.txt"

    def run_api(*, fallback_from_cli_error: Exception | None = None) -> dict[str, object]:
        if fallback_from_cli_error is not None:
            write_artifact(
                task_dir,
                f"{prefix}_cli_failure_before_api.txt",
                str(fallback_from_cli_error),
            )
        api_text = api_backend.create_openai_markdown(
            prompt=api_prompt,
            task_dir=task_dir,
            prefix=prefix,
            model=openai_api_model,
            reasoning_effort=openai_api_reasoning_effort,
            timeout_seconds=openai_api_timeout_seconds,
            max_output_tokens=openai_api_max_output_tokens,
            dry_run=dry_run,
        )
        stdout_log.write_text(
            "[API]\n"
            f"model={openai_api_model}\n"
            f"reasoning_effort={openai_api_reasoning_effort}\n",
            encoding="utf-8",
        )
        stderr_log.write_text("", encoding="utf-8")
        if not dry_run:
            output_file.write_text(api_text, encoding="utf-8")
            if mode == "review" and review_requests_changes(api_text):
                fix_packet = extract_fix_packet_from_review(api_text)
                if not fix_packet:
                    raise RuntimeError(
                        "API review returned 状态：需修改 but did not include a "
                        "`## 8. Claude Code 修复包` section."
                    )
                (task_dir / "handoff/50_claude_fix_packet.md").write_text(
                    fix_packet, encoding="utf-8"
                )
        return {
            "backend": "api",
            "fallback": fallback_from_cli_error is not None,
        }

    if agent_backend == "api":
        return run_api()

    try:
        command = [
            *resolve_cli_invocation(cli_bin),
            "exec",
            "-m",
            model,
            "-c",
            f'model_reasoning_effort="{reasoning_effort}"',
            "--skip-git-repo-check",
            "--ephemeral",
            "--dangerously-bypass-approvals-and-sandbox",
            "-C",
            str(workspace_root),
            *add_dir_args(workspace_root, code_root),
            "-o",
            str(output_file),
            "-",
        ]
        run_subprocess(
            command,
            cwd=workspace_root,
            stdin_text=prompt,
            stdout_log=stdout_log,
            stderr_log=stderr_log,
            dry_run=dry_run,
            timeout_seconds=cli_timeout_seconds,
        )
        return {"backend": "cli", "fallback": False}
    except Exception as exc:
        should_fallback = agent_backend == "auto" or api_fallback_enabled
        if should_fallback:
            return run_api(fallback_from_cli_error=exc)
        raise


def run_claude(
    task_dir: Path,
    workspace_root: Path,
    code_root: Path,
    cli_bin: str,
    mode: str,
    dry_run: bool,
    *,
    model: str | None = None,
    effort: str = "max",
    agent_backend: str = "cli",
    cli_timeout_seconds: int = 1800,
) -> dict[str, object]:
    if agent_backend == "api":
        raise RuntimeError(
            f"{CODE_STAGE_REQUIRES_CLAUDE_CLI}: Claude Code stages modify local files "
            "and cannot be executed by API fallback."
        )

    if mode == "implement":
        prompt = build_claude_implement_prompt(task_dir, code_root)
        prefix = "claude_implementation"
    else:
        prompt = build_claude_fix_prompt(task_dir, code_root)
        prefix = "claude_fix"

    write_artifact(task_dir, f"{prefix}_prompt.md", prompt)
    stdout_log = task_dir / "artifacts" / f"{prefix}_stdout.txt"
    stderr_log = task_dir / "artifacts" / f"{prefix}_stderr.txt"

    try:
        command = [
            *resolve_cli_invocation(cli_bin),
            *add_dir_args(workspace_root, code_root),
            "-p",
            *(["--model", model] if model else []),
            "--effort",
            effort,
            "--permission-mode",
            "bypassPermissions",
            "--no-session-persistence",
            "--output-format",
            "text",
        ]
        run_subprocess(
            command,
            cwd=workspace_root,
            stdin_text=prompt,
            stdout_log=stdout_log,
            stderr_log=stderr_log,
            dry_run=dry_run,
            timeout_seconds=cli_timeout_seconds,
        )
        return {"backend": "cli", "fallback": False}
    except Exception as exc:
        raise RuntimeError(
            f"{CODE_STAGE_REQUIRES_CLAUDE_CLI}: Claude Code CLI failed and API "
            "fallback is intentionally disabled for code-modifying stages. {exc}"
        ) from exc


def main() -> None:
    args = parse_args()
    config = workflow_config.load_config(args.config)
    task_dir = ensure_task_paths(args.task_dir)
    workspace_root = infer_workspace_root(args.workspace_root)
    code_root = infer_code_root(task_dir, args.code_root)
    agent_backend = workflow_config.get_agent_backend(config, args.agent_backend)
    api_fallback_enabled = workflow_config.get_bool(
        config, "api_fallback_enabled", args.api_fallback_enabled
    )
    codex_bin = workflow_config.get_string(config, "codex_bin", args.codex_bin)
    claude_bin = workflow_config.get_string(config, "claude_bin", args.claude_bin)
    codex_model = workflow_config.get_string(config, "codex_model", args.codex_model)
    codex_reasoning_effort = workflow_config.get_string(
        config, "codex_reasoning_effort", args.codex_reasoning_effort
    )
    claude_model = workflow_config.get_optional_string(config, "claude_model", args.claude_model)
    claude_effort = workflow_config.get_string(config, "claude_effort", args.claude_effort)
    openai_api_model = workflow_config.get_string(
        config, "openai_api_model", args.openai_api_model
    )
    openai_api_reasoning_effort = workflow_config.get_string(
        config, "openai_api_reasoning_effort", args.openai_api_reasoning_effort
    )
    openai_api_timeout_seconds = workflow_config.get_int(
        config,
        "openai_api_timeout_seconds",
        args.openai_api_timeout_seconds,
        minimum=1,
    )
    openai_api_max_output_tokens = workflow_config.get_int(
        config,
        "openai_api_max_output_tokens",
        args.openai_api_max_output_tokens,
        minimum=1,
    )
    agent_cli_timeout_seconds = workflow_config.get_int(
        config,
        "agent_cli_timeout_seconds",
        args.agent_cli_timeout_seconds,
        minimum=1,
    )

    if args.command == "codex-plan":
        run_codex(
            task_dir,
            workspace_root,
            code_root,
            codex_bin,
            "plan",
            args.dry_run,
            model=codex_model,
            reasoning_effort=codex_reasoning_effort,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            cli_timeout_seconds=agent_cli_timeout_seconds,
        )
    elif args.command == "codex-review":
        run_codex(
            task_dir,
            workspace_root,
            code_root,
            codex_bin,
            "review",
            args.dry_run,
            model=codex_model,
            reasoning_effort=codex_reasoning_effort,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            cli_timeout_seconds=agent_cli_timeout_seconds,
        )
    elif args.command == "claude-implement":
        run_claude(
            task_dir,
            workspace_root,
            code_root,
            claude_bin,
            "implement",
            args.dry_run,
            model=claude_model,
            effort=claude_effort,
            agent_backend=agent_backend,
            cli_timeout_seconds=agent_cli_timeout_seconds,
        )
    elif args.command == "claude-fix":
        run_claude(
            task_dir,
            workspace_root,
            code_root,
            claude_bin,
            "fix",
            args.dry_run,
            model=claude_model,
            effort=claude_effort,
            agent_backend=agent_backend,
            cli_timeout_seconds=agent_cli_timeout_seconds,
        )
    else:
        raise ValueError(f"Unsupported command: {args.command}")


if __name__ == "__main__":
    main()
