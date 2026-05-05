from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import traceback
from pathlib import Path

import bootstrap_task
import run_agent_cli
import workflow_config


STAGE_CODEX_PLAN = "codex-plan"
STAGE_CLAUDE_IMPLEMENT = "claude-implement"
STAGE_CODEX_REVIEW = "codex-review"
STAGE_CLAUDE_FIX = "claude-fix"

STATUS_PASSED = "通过"
STATUS_NEEDS_CHANGES = "需修改"
STATUS_BLOCKED = "阻断"
STATUS_UNKNOWN = "未知"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the full Codex <-> Claude Code file-handoff workflow until pass, "
            "block, or max rounds."
        )
    )
    parser.add_argument(
        "task_dir",
        type=Path,
        nargs="?",
        help="Existing task directory under workflow/tasks. Omit when creating from --requirement.",
    )
    parser.add_argument(
        "--task-name",
        help="Task name used when creating a new task from --requirement.",
    )
    parser.add_argument(
        "--requirement",
        type=Path,
        help="Requirement markdown file used to create a new task.",
    )
    parser.add_argument(
        "--code-root",
        type=Path,
        help="Code root path. Required for new tasks; optional override for existing tasks.",
    )
    parser.add_argument(
        "--tasks-root",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "tasks",
        help="Task output root when creating a new task.",
    )
    parser.add_argument(
        "--workspace-root",
        type=Path,
        help="Workspace root passed to agent CLIs. Defaults to repository/workspace root.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="Optional workflow config JSON. Defaults to workflow/config.json.",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        help="Override config/TASK.md maximum automatic implementation/review rounds.",
    )
    parser.add_argument("--codex-bin", help="Override config Codex CLI executable.")
    parser.add_argument("--claude-bin", help="Override config Claude Code CLI executable.")
    parser.add_argument(
        "--agent-backend",
        choices=("cli", "api", "auto"),
        help="Override config backend selection.",
    )
    parser.add_argument(
        "--api-fallback-enabled",
        action="store_true",
        default=None,
        help="Enable API fallback when CLI document stages fail.",
    )
    parser.add_argument("--codex-model", help="Override config Codex model.")
    parser.add_argument(
        "--codex-reasoning-effort",
        help="Override config Codex reasoning effort.",
    )
    parser.add_argument("--claude-model", help="Override config Claude Code model.")
    parser.add_argument("--claude-effort", help="Override config Claude effort.")
    parser.add_argument("--openai-api-model", help="Override config OpenAI API model.")
    parser.add_argument(
        "--openai-api-reasoning-effort",
        help="Override config OpenAI API reasoning effort.",
    )
    parser.add_argument(
        "--openai-api-timeout-seconds",
        type=int,
        help="Override config OpenAI API timeout.",
    )
    parser.add_argument(
        "--openai-api-max-output-tokens",
        type=int,
        help="Override config OpenAI API max output tokens.",
    )
    parser.add_argument(
        "--agent-cli-timeout-seconds",
        type=int,
        help="Override config Codex/Claude CLI subprocess timeout.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Write prompts and state, but do not invoke Codex or Claude Code.",
    )
    return parser.parse_args()


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def slug_task_dir(task_name: str, tasks_root: Path) -> Path:
    task_id = f"{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}_{bootstrap_task.slugify(task_name)}"
    return tasks_root.resolve() / task_id


def create_task(args: argparse.Namespace, config: dict) -> Path:
    if not args.requirement:
        raise ValueError("Either provide an existing task_dir or pass --requirement.")
    if not args.task_name:
        raise ValueError("--task-name is required when creating a task from --requirement.")
    if not args.code_root:
        raise ValueError("--code-root is required when creating a task from --requirement.")

    task_dir = slug_task_dir(args.task_name, args.tasks_root)
    templates_dir = Path(__file__).resolve().parent.parent / "templates"
    created_at = dt.datetime.now()
    task_id = task_dir.name

    if task_dir.exists():
        raise FileExistsError(f"Task directory already exists: {task_dir}")

    max_rounds = workflow_config.resolve_max_rounds(args.max_rounds, config)
    snapshot_max_depth = workflow_config.get_int(config, "code_snapshot_max_depth", minimum=1)
    snapshot_max_entries = workflow_config.get_int(config, "code_snapshot_max_entries", minimum=1)
    key_files_max_count = workflow_config.get_int(config, "key_files_max_count", minimum=1)

    for subdir in ("input", "handoff", "reports", "artifacts"):
        (task_dir / subdir).mkdir(parents=True, exist_ok=True)

    code_root_value = str(args.code_root.resolve())
    replacements = {
        "TASK_NAME": args.task_name,
        "TASK_ID": task_id,
        "CREATED_AT": created_at.isoformat(timespec="seconds"),
        "CODE_ROOT": code_root_value,
        "MAX_ROUNDS": str(max_rounds),
    }

    bootstrap_task.write_requirement(task_dir / "input/00_requirement.md", args.requirement)
    bootstrap_task.write_code_snapshot(
        task_dir / "input/01_codebase_snapshot.md",
        args.code_root,
        max_depth=snapshot_max_depth,
        max_entries=snapshot_max_entries,
        max_key_files=key_files_max_count,
    )
    bootstrap_task.write_task_overview(
        task_dir / "TASK.md",
        args.task_name,
        task_id,
        code_root_value,
        max_rounds,
    )

    for destination, template_name in bootstrap_task.TEMPLATE_FILES.items():
        rendered = bootstrap_task.render_template(templates_dir / template_name, replacements)
        (task_dir / destination).write_text(rendered, encoding="utf-8")

    matlab_placeholder = (
        "# MATLAB 静态检查报告\n\n"
        "该文件优先由 MATLAB MCP 结果整理生成；若无 MATLAB MCP，则由 "
        "`python workflow/scripts/run_matlab_check.py ...` 生成或覆盖。\n"
    )
    (task_dir / "reports/30_matlab_check_report.md").write_text(
        matlab_placeholder, encoding="utf-8"
    )
    return task_dir


def parse_max_rounds(task_dir: Path, override: int | None, config: dict) -> int:
    if override is not None:
        return workflow_config.resolve_max_rounds(override, config)

    task_md = task_dir / "TASK.md"
    text = task_md.read_text(encoding="utf-8")
    match = re.search(r"-\s*最大自动迭代轮次：`?(\d+)`?", text)
    if not match:
        return workflow_config.resolve_max_rounds(None, config)
    return max(1, int(match.group(1)))


def parse_review_status(review_text: str) -> str:
    match = re.search(r"-\s*状态\s*[：:]\s*`?([^`\n]+)`?", review_text)
    if not match:
        return STATUS_UNKNOWN

    raw_status = match.group(1).strip()
    if "[通过" in raw_status or "[需修改" in raw_status or "[阻断" in raw_status:
        return STATUS_UNKNOWN
    if STATUS_BLOCKED in raw_status:
        return STATUS_BLOCKED
    if STATUS_NEEDS_CHANGES in raw_status:
        return STATUS_NEEDS_CHANGES
    if STATUS_PASSED in raw_status:
        return STATUS_PASSED
    return STATUS_UNKNOWN


def is_actionable_fix_packet(task_dir: Path) -> bool:
    packet = task_dir / "handoff/50_claude_fix_packet.md"
    if not packet.exists():
        return False
    text = packet.read_text(encoding="utf-8").strip()
    if not text:
        return False
    placeholders = ("[填写]", "{{", "}}")
    return not any(marker in text for marker in placeholders)


def state_path(task_dir: Path) -> Path:
    return task_dir / "artifacts/full_workflow_state.json"


def write_state(task_dir: Path, state: dict) -> None:
    state["updated_at"] = now_iso()
    path = state_path(task_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def run_stage(
    stage: str,
    *,
    task_dir: Path,
    workspace_root: Path,
    code_root: Path,
    codex_bin: str,
    claude_bin: str,
    agent_backend: str,
    api_fallback_enabled: bool,
    codex_model: str,
    codex_reasoning_effort: str,
    claude_model: str | None,
    claude_effort: str,
    openai_api_model: str,
    openai_api_reasoning_effort: str,
    openai_api_timeout_seconds: int,
    openai_api_max_output_tokens: int,
    agent_cli_timeout_seconds: int,
    dry_run: bool,
) -> dict[str, object]:
    if stage == STAGE_CODEX_PLAN:
        return run_agent_cli.run_codex(
            task_dir,
            workspace_root,
            code_root,
            codex_bin,
            "plan",
            dry_run,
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
    if stage == STAGE_CODEX_REVIEW:
        return run_agent_cli.run_codex(
            task_dir,
            workspace_root,
            code_root,
            codex_bin,
            "review",
            dry_run,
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
    if stage == STAGE_CLAUDE_IMPLEMENT:
        return run_agent_cli.run_claude(
            task_dir,
            workspace_root,
            code_root,
            claude_bin,
            "implement",
            dry_run,
            model=claude_model,
            effort=claude_effort,
            agent_backend=agent_backend,
            cli_timeout_seconds=agent_cli_timeout_seconds,
        )
    if stage == STAGE_CLAUDE_FIX:
        return run_agent_cli.run_claude(
            task_dir,
            workspace_root,
            code_root,
            claude_bin,
            "fix",
            dry_run,
            model=claude_model,
            effort=claude_effort,
            agent_backend=agent_backend,
            cli_timeout_seconds=agent_cli_timeout_seconds,
        )
    raise ValueError(f"Unsupported stage: {stage}")


def run_stage_with_state(
    state: dict,
    stage: str,
    *,
    round_no: int | None,
    task_dir: Path,
    workspace_root: Path,
    code_root: Path,
    codex_bin: str,
    claude_bin: str,
    agent_backend: str,
    api_fallback_enabled: bool,
    codex_model: str,
    codex_reasoning_effort: str,
    claude_model: str | None,
    claude_effort: str,
    openai_api_model: str,
    openai_api_reasoning_effort: str,
    openai_api_timeout_seconds: int,
    openai_api_max_output_tokens: int,
    agent_cli_timeout_seconds: int,
    dry_run: bool,
) -> None:
    event = {
        "stage": stage,
        "round": round_no,
        "started_at": now_iso(),
        "status": "running",
    }
    state["events"].append(event)
    write_state(task_dir, state)

    try:
        print(f"[{now_iso()}] running {stage}" + (f" round {round_no}" if round_no else ""))
        result = run_stage(
            stage,
            task_dir=task_dir,
            workspace_root=workspace_root,
            code_root=code_root,
            codex_bin=codex_bin,
            claude_bin=claude_bin,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            codex_model=codex_model,
            codex_reasoning_effort=codex_reasoning_effort,
            claude_model=claude_model,
            claude_effort=claude_effort,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            agent_cli_timeout_seconds=agent_cli_timeout_seconds,
            dry_run=dry_run,
        )
    except Exception as exc:
        event["status"] = "failed"
        event["ended_at"] = now_iso()
        event["error"] = str(exc)
        event["traceback"] = traceback.format_exc()
        if run_agent_cli.CODE_STAGE_REQUIRES_CLAUDE_CLI in str(exc):
            state["final_status"] = run_agent_cli.CODE_STAGE_REQUIRES_CLAUDE_CLI
        else:
            state["final_status"] = "failed"
        write_state(task_dir, state)
        raise

    event["backend"] = result.get("backend")
    event["fallback"] = bool(result.get("fallback"))
    event["status"] = "completed_with_api_fallback" if result.get("fallback") else "completed"
    event["ended_at"] = now_iso()
    write_state(task_dir, state)


def run_full_workflow(args: argparse.Namespace) -> int:
    config = workflow_config.load_config(args.config)
    task_dir = args.task_dir.resolve() if args.task_dir else create_task(args, config).resolve()
    task_dir = run_agent_cli.ensure_task_paths(task_dir)
    workspace_root = run_agent_cli.infer_workspace_root(args.workspace_root)
    code_root = run_agent_cli.infer_code_root(task_dir, args.code_root)
    max_rounds = parse_max_rounds(task_dir, args.max_rounds, config)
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

    state = {
        "task_dir": str(task_dir),
        "workspace_root": str(workspace_root),
        "code_root": str(code_root),
        "config_path": str(config.get("_config_path", "")),
        "agent_backend": agent_backend,
        "api_fallback_enabled": api_fallback_enabled,
        "codex_bin": codex_bin,
        "claude_bin": claude_bin,
        "codex_model": codex_model,
        "codex_reasoning_effort": codex_reasoning_effort,
        "claude_model": claude_model or "",
        "claude_effort": claude_effort,
        "openai_api_model": openai_api_model,
        "openai_api_reasoning_effort": openai_api_reasoning_effort,
        "openai_api_timeout_seconds": openai_api_timeout_seconds,
        "openai_api_max_output_tokens": openai_api_max_output_tokens,
        "agent_cli_timeout_seconds": agent_cli_timeout_seconds,
        "started_at": now_iso(),
        "updated_at": now_iso(),
        "max_rounds": max_rounds,
        "dry_run": args.dry_run,
        "final_status": "running",
        "events": [],
    }
    write_state(task_dir, state)

    print(f"Task: {task_dir}")
    print(f"Code root: {code_root}")
    print(f"Max rounds: {max_rounds}")

    run_stage_with_state(
        state,
        STAGE_CODEX_PLAN,
        round_no=None,
        task_dir=task_dir,
        workspace_root=workspace_root,
        code_root=code_root,
        codex_bin=codex_bin,
        claude_bin=claude_bin,
        agent_backend=agent_backend,
        api_fallback_enabled=api_fallback_enabled,
        codex_model=codex_model,
        codex_reasoning_effort=codex_reasoning_effort,
        claude_model=claude_model,
        claude_effort=claude_effort,
        openai_api_model=openai_api_model,
        openai_api_reasoning_effort=openai_api_reasoning_effort,
        openai_api_timeout_seconds=openai_api_timeout_seconds,
        openai_api_max_output_tokens=openai_api_max_output_tokens,
        agent_cli_timeout_seconds=agent_cli_timeout_seconds,
        dry_run=args.dry_run,
    )

    if args.dry_run:
        run_stage_with_state(
            state,
            STAGE_CLAUDE_IMPLEMENT,
            round_no=1,
            task_dir=task_dir,
            workspace_root=workspace_root,
            code_root=code_root,
            codex_bin=codex_bin,
            claude_bin=claude_bin,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            codex_model=codex_model,
            codex_reasoning_effort=codex_reasoning_effort,
            claude_model=claude_model,
            claude_effort=claude_effort,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            agent_cli_timeout_seconds=agent_cli_timeout_seconds,
            dry_run=True,
        )
        run_stage_with_state(
            state,
            STAGE_CODEX_REVIEW,
            round_no=1,
            task_dir=task_dir,
            workspace_root=workspace_root,
            code_root=code_root,
            codex_bin=codex_bin,
            claude_bin=claude_bin,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            codex_model=codex_model,
            codex_reasoning_effort=codex_reasoning_effort,
            claude_model=claude_model,
            claude_effort=claude_effort,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            agent_cli_timeout_seconds=agent_cli_timeout_seconds,
            dry_run=True,
        )
        state["final_status"] = "dry_run_complete"
        write_state(task_dir, state)
        print(f"Dry run complete. State: {state_path(task_dir)}")
        return 0

    for round_no in range(1, max_rounds + 1):
        implementation_stage = STAGE_CLAUDE_IMPLEMENT if round_no == 1 else STAGE_CLAUDE_FIX
        run_stage_with_state(
            state,
            implementation_stage,
            round_no=round_no,
            task_dir=task_dir,
            workspace_root=workspace_root,
            code_root=code_root,
            codex_bin=codex_bin,
            claude_bin=claude_bin,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            codex_model=codex_model,
            codex_reasoning_effort=codex_reasoning_effort,
            claude_model=claude_model,
            claude_effort=claude_effort,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            agent_cli_timeout_seconds=agent_cli_timeout_seconds,
            dry_run=False,
        )
        run_stage_with_state(
            state,
            STAGE_CODEX_REVIEW,
            round_no=round_no,
            task_dir=task_dir,
            workspace_root=workspace_root,
            code_root=code_root,
            codex_bin=codex_bin,
            claude_bin=claude_bin,
            agent_backend=agent_backend,
            api_fallback_enabled=api_fallback_enabled,
            codex_model=codex_model,
            codex_reasoning_effort=codex_reasoning_effort,
            claude_model=claude_model,
            claude_effort=claude_effort,
            openai_api_model=openai_api_model,
            openai_api_reasoning_effort=openai_api_reasoning_effort,
            openai_api_timeout_seconds=openai_api_timeout_seconds,
            openai_api_max_output_tokens=openai_api_max_output_tokens,
            agent_cli_timeout_seconds=agent_cli_timeout_seconds,
            dry_run=False,
        )

        review_path = task_dir / "reports/40_codex_review_report.md"
        review_status = parse_review_status(review_path.read_text(encoding="utf-8"))
        state["last_review_status"] = review_status
        state["last_review_round"] = round_no
        write_state(task_dir, state)
        print(f"[{now_iso()}] review status: {review_status}")

        if review_status == STATUS_PASSED:
            state["final_status"] = "passed"
            write_state(task_dir, state)
            print(f"Workflow passed. State: {state_path(task_dir)}")
            return 0

        if review_status == STATUS_BLOCKED:
            state["final_status"] = "blocked"
            write_state(task_dir, state)
            print(f"Workflow blocked. State: {state_path(task_dir)}")
            return 2

        if review_status == STATUS_UNKNOWN:
            state["final_status"] = "blocked_unknown_review_status"
            write_state(task_dir, state)
            print(
                "Workflow stopped: Codex review did not contain a concrete "
                "`状态：通过/需修改/阻断` value."
            )
            return 2

        if round_no >= max_rounds:
            state["final_status"] = "blocked_max_rounds_reached"
            write_state(task_dir, state)
            print("Workflow stopped: max rounds reached before review passed.")
            return 2

        if not is_actionable_fix_packet(task_dir):
            state["final_status"] = "blocked_missing_fix_packet"
            write_state(task_dir, state)
            print(
                "Workflow stopped: review requested changes, but "
                "`handoff/50_claude_fix_packet.md` is missing or still has placeholders."
            )
            return 2

    state["final_status"] = "blocked_max_rounds_reached"
    write_state(task_dir, state)
    return 2


def main() -> None:
    args = parse_args()
    exit_code = run_full_workflow(args)
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
