from __future__ import annotations

import argparse
import datetime as dt
import re
import shutil
from pathlib import Path

import workflow_config


TEMPLATE_FILES = {
    "handoff/10_codex_execution_plan.md": "10_codex_execution_plan_template.md",
    "handoff/20_claude_implementation_packet.md": "20_claude_implementation_packet_template.md",
    "reports/40_codex_review_report.md": "40_codex_review_report_template.md",
    "handoff/50_claude_fix_packet.md": "50_claude_fix_packet_template.md",
}

IGNORE_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a file-based multi-agent task workspace."
    )
    parser.add_argument("task_name", help="Human readable task name.")
    parser.add_argument(
        "--requirement",
        type=Path,
        help="Optional requirement markdown file to copy into the task.",
    )
    parser.add_argument(
        "--code-root",
        type=Path,
        help="Optional code root to snapshot for Codex planning.",
    )
    parser.add_argument(
        "--tasks-root",
        type=Path,
        help="Task output root directory.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="Optional workflow config JSON. Defaults to workflow/config.json.",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        help="Override config max_rounds for this task.",
    )
    return parser.parse_args()


def slugify(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned[:80] or "task"


def safe_rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def build_tree(root: Path, max_depth: int = 4, max_entries: int = 200) -> str:
    root = root.resolve()
    lines: list[str] = [f"{root.name}/"]
    count = 0

    def walk(current: Path, prefix: str, depth: int) -> None:
        nonlocal count
        if depth >= max_depth or count >= max_entries:
            return

        entries = sorted(
            [item for item in current.iterdir() if item.name not in IGNORE_DIRS],
            key=lambda item: (not item.is_dir(), item.name.lower()),
        )

        for index, entry in enumerate(entries):
            if count >= max_entries:
                break
            connector = "└─ " if index == len(entries) - 1 else "├─ "
            suffix = "/" if entry.is_dir() else ""
            lines.append(f"{prefix}{connector}{entry.name}{suffix}")
            count += 1
            if entry.is_dir():
                next_prefix = prefix + ("   " if index == len(entries) - 1 else "│  ")
                walk(entry, next_prefix, depth + 1)

    walk(root, "", 0)
    if count >= max_entries:
        lines.append("... (truncated)")
    return "\n".join(lines)


def collect_key_files(root: Path, max_files: int = 50) -> list[str]:
    patterns = ("*.m", "*.mlx", "*.py", "*.md")
    files: list[Path] = []
    for pattern in patterns:
        files.extend(root.rglob(pattern))
    filtered = [
        path
        for path in files
        if all(part not in IGNORE_DIRS for part in path.parts) and path.is_file()
    ]
    filtered = sorted(set(filtered), key=lambda item: str(item).lower())
    return [safe_rel(path, root) for path in filtered[:max_files]]


def render_template(template_path: Path, replacements: dict[str, str]) -> str:
    text = template_path.read_text(encoding="utf-8")
    for key, value in replacements.items():
        text = text.replace(f"{{{{{key}}}}}", value)
    return text


def write_requirement(target: Path, requirement: Path | None) -> None:
    if requirement:
        content = requirement.read_text(encoding="utf-8")
    else:
        content = "# 需求文档\n\n请在这里粘贴或整理本轮任务的正式需求。\n"
    target.write_text(content, encoding="utf-8")


def write_code_snapshot(
    target: Path,
    code_root: Path | None,
    *,
    max_depth: int = 4,
    max_entries: int = 200,
    max_key_files: int = 50,
) -> None:
    if not code_root:
        content = (
            "# 代码快照\n\n"
            "尚未提供 `--code-root`。\n\n"
            "请手动补充：\n"
            "1. 工程根目录绝对路径\n"
            "2. 关键入口文件\n"
            "3. 目标 `.m` 文件列表\n"
            "4. 当前你认为最相关的函数调用链\n"
        )
        target.write_text(content, encoding="utf-8")
        return

    code_root = code_root.resolve()
    key_files = collect_key_files(code_root, max_files=max_key_files)
    tree = build_tree(code_root, max_depth=max_depth, max_entries=max_entries)
    key_file_lines = "\n".join(f"{idx + 1}. `{path}`" for idx, path in enumerate(key_files))
    if not key_file_lines:
        key_file_lines = "1. 未扫描到 `.m` / `.mlx` / `.py` / `.md` 文件"

    content = (
        "# 代码快照\n\n"
        f"- 代码根目录：`{code_root}`\n\n"
        "## 目录树\n\n"
        "```text\n"
        f"{tree}\n"
        "```\n\n"
        "## 关键文件清单\n\n"
        f"{key_file_lines}\n"
    )
    target.write_text(content, encoding="utf-8")


def write_task_overview(
    target: Path, task_name: str, task_id: str, code_root: str, max_rounds: int
) -> None:
    content = (
        "# 任务概览\n\n"
        f"- 任务名：`{task_name}`\n"
        f"- 任务 ID：`{task_id}`\n"
        f"- 创建时间：`{dt.datetime.now().isoformat(timespec='seconds')}`\n"
        f"- 目标代码根目录：`{code_root}`\n"
        f"- 最大自动迭代轮次：`{max_rounds}`\n\n"
        "达到最大轮次后，必须停止继续追加新一轮 agent 循环，转为人工决策、重写计划或拆小任务。\n\n"
        "## 当前状态\n\n"
        "1. `input/00_requirement.md`：待确认\n"
        "2. `handoff/10_codex_execution_plan.md`：待 Codex 填写\n"
        "3. `handoff/20_claude_implementation_packet.md`：待 Claude Code 执行\n"
        "4. `reports/30_matlab_check_report.md`：待生成\n"
        "5. `reports/40_codex_review_report.md`：待 Codex 复审\n"
        "6. `handoff/50_claude_fix_packet.md`：按需填写\n"
    )
    target.write_text(content, encoding="utf-8")


def main() -> None:
    args = parse_args()
    config = workflow_config.load_config(args.config)
    max_rounds = workflow_config.resolve_max_rounds(args.max_rounds, config)
    snapshot_max_depth = workflow_config.get_int(config, "code_snapshot_max_depth", minimum=1)
    snapshot_max_entries = workflow_config.get_int(config, "code_snapshot_max_entries", minimum=1)
    key_files_max_count = workflow_config.get_int(config, "key_files_max_count", minimum=1)
    now = dt.datetime.now()
    task_id = f"{now.strftime('%Y%m%d_%H%M%S')}_{slugify(args.task_name)}"
    tasks_root = args.tasks_root or Path(__file__).resolve().parent.parent / "tasks"
    task_dir = tasks_root.resolve() / task_id
    templates_dir = Path(__file__).resolve().parent.parent / "templates"

    if task_dir.exists():
        raise FileExistsError(f"Task directory already exists: {task_dir}")

    for subdir in ("input", "handoff", "reports", "artifacts"):
        (task_dir / subdir).mkdir(parents=True, exist_ok=True)

    code_root_value = str(args.code_root.resolve()) if args.code_root else "[待填写工程根目录]"
    replacements = {
        "TASK_NAME": args.task_name,
        "TASK_ID": task_id,
        "CREATED_AT": now.isoformat(timespec="seconds"),
        "CODE_ROOT": code_root_value,
        "MAX_ROUNDS": str(max_rounds),
    }

    write_requirement(task_dir / "input/00_requirement.md", args.requirement)
    write_code_snapshot(
        task_dir / "input/01_codebase_snapshot.md",
        args.code_root,
        max_depth=snapshot_max_depth,
        max_entries=snapshot_max_entries,
        max_key_files=key_files_max_count,
    )
    write_task_overview(
        task_dir / "TASK.md", args.task_name, task_id, code_root_value, max_rounds
    )

    for destination, template_name in TEMPLATE_FILES.items():
        rendered = render_template(templates_dir / template_name, replacements)
        (task_dir / destination).write_text(rendered, encoding="utf-8")

    matlab_placeholder = (
        "# MATLAB 静态检查报告\n\n"
        "该文件优先由 MATLAB MCP 结果整理生成；若无 MATLAB MCP，则由 `python workflow/scripts/run_matlab_check.py ...` 生成或覆盖。\n"
    )
    (task_dir / "reports/30_matlab_check_report.md").write_text(
        matlab_placeholder, encoding="utf-8"
    )

    print(f"Created task: {task_dir}")


if __name__ == "__main__":
    main()
