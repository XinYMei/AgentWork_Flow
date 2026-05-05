from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import workflow_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run MATLAB checkcode on a file or directory and emit a markdown report."
    )
    parser.add_argument(
        "targets",
        type=Path,
        nargs="+",
        help="One or more MATLAB files or directories to scan. Prefer passing the actual changed .m files instead of a repository root.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Markdown report output path.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="Optional workflow config JSON. Defaults to workflow/config.json.",
    )
    parser.add_argument(
        "--matlab",
        default=None,
        help="Optional MATLAB executable path. Resolution order is: --matlab > MATLAB_EXE env var > matlab in PATH.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        help="Override config MATLAB invocation timeout in seconds.",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        help="Override config maximum number of .m files allowed after target expansion.",
    )
    parser.add_argument(
        "--allow-large-scan",
        action="store_true",
        help="Allow scanning more than --max-files expanded .m files.",
    )
    return parser.parse_args()


def expand_matlab_targets(
    targets: list[Path], max_files: int, allow_large_scan: bool
) -> tuple[list[Path], list[Path]]:
    expanded: list[Path] = []
    resolved_targets: list[Path] = []

    for raw_target in targets:
        target = raw_target.resolve()
        resolved_targets.append(target)
        if target.is_file():
            if target.suffix.lower() != ".m":
                raise ValueError(f"Target file is not a .m file: {target}")
            expanded.append(target)
            continue
        if not target.is_dir():
            raise FileNotFoundError(f"Target does not exist: {target}")
        expanded.extend(path.resolve() for path in target.rglob("*.m") if path.is_file())

    files = sorted(set(expanded))
    if not files:
        raise FileNotFoundError(
            "No .m files found under the provided target(s). "
            "Pass the actual changed MATLAB files or a narrower subdirectory."
        )
    if not allow_large_scan and len(files) > max_files:
        raise ValueError(
            f"Expanded to {len(files)} MATLAB files, exceeding --max-files={max_files}. "
            "Pass the actual changed files, narrow the target directory, or explicitly use --allow-large-scan."
        )
    return files, resolved_targets


def matlab_path_string(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def write_runner(temp_dir: Path, files_json: Path, output_json: Path) -> Path:
    runner = temp_dir / "run_checkcode_export.m"
    runner.write_text(
        (
            f"inputFile = '{matlab_path_string(files_json)}';\n"
            f"outputFile = '{matlab_path_string(output_json)}';\n"
            "rawFiles = jsondecode(fileread(inputFile));\n"
            "if ischar(rawFiles) || isstring(rawFiles)\n"
            "    files = cellstr(rawFiles);\n"
            "else\n"
            "    files = cellstr(string(rawFiles));\n"
            "end\n"
            "report = struct('file', {}, 'issues', {}, 'error', {});\n"
            "for i = 1:numel(files)\n"
            "    try\n"
            "        issues = checkcode(files{i}, '-id');\n"
            "        report(i).file = files{i};\n"
            "        report(i).issues = issues;\n"
            "        report(i).error = '';\n"
            "    catch ME\n"
            "        report(i).file = files{i};\n"
            "        report(i).issues = struct([]);\n"
            "        report(i).error = getReport(ME, 'extended', 'hyperlinks', 'off');\n"
            "    end\n"
            "end\n"
            "fid = fopen(outputFile, 'w');\n"
            "fwrite(fid, jsonencode(report), 'char');\n"
            "fclose(fid);\n"
        ),
        encoding="utf-8",
    )
    return runner


def ensure_list(value: object) -> list[dict]:
    if value in (None, [], ""):
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return []


def resolve_matlab_executable(cli_value: str | None) -> str:
    if cli_value:
        if shutil.which(cli_value) or Path(cli_value).exists():
            return cli_value
        raise FileNotFoundError(f"MATLAB executable not found via --matlab: {cli_value}")

    env_value = os.environ.get("MATLAB_EXE", "").strip()
    if env_value:
        if shutil.which(env_value) or Path(env_value).exists():
            return env_value
        raise FileNotFoundError(
            f"MATLAB executable not found via MATLAB_EXE: {env_value}"
        )

    path_value = shutil.which("matlab")
    if path_value:
        return path_value

    raise FileNotFoundError(
        "No local MATLAB runtime found. "
        "If the current agent has MATLAB MCP, use that path instead; "
        "otherwise set MATLAB_EXE or provide --matlab."
    )


def run_checkcode(matlab_bin: str, files: list[Path], timeout: int) -> tuple[list[dict], str, str]:

    with tempfile.TemporaryDirectory() as temp_name:
        temp_dir = Path(temp_name)
        files_json = temp_dir / "files.json"
        output_json = temp_dir / "report.json"
        files_json.write_text(
            json.dumps([str(path.resolve()) for path in files], ensure_ascii=False),
            encoding="utf-8",
        )
        runner = write_runner(temp_dir, files_json, output_json)

        command = [matlab_bin, "-batch", f"run('{matlab_path_string(runner)}')"]
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

        if not output_json.exists():
            raise RuntimeError(
                "MATLAB did not produce a report.\n"
                f"stdout:\n{completed.stdout}\n\nstderr:\n{completed.stderr}"
            )

        data = json.loads(output_json.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = [data]
        return data, completed.stdout, completed.stderr


def issue_count(report: list[dict]) -> int:
    return sum(len(ensure_list(item.get("issues"))) for item in report)


def format_markdown(
    report: list[dict], scan_targets: list[Path], stdout: str, stderr: str
) -> str:
    total_issues = issue_count(report)
    target_lines = "\n".join(f"  - `{path}`" for path in scan_targets)
    lines = [
        "# MATLAB 静态检查报告",
        "",
        f"- 生成时间：`{dt.datetime.now().isoformat(timespec='seconds')}`",
        f"- 扫描输入数：`{len(scan_targets)}`",
        f"- 扫描文件数：`{len(report)}`",
        f"- 问题总数：`{total_issues}`",
        "",
        "## 扫描输入",
        "",
        target_lines,
        "",
        "## 概览",
        "",
        "| 文件 | 问题数 | 状态 |",
        "|------|--------|------|",
    ]

    for item in report:
        issues = ensure_list(item.get("issues"))
        status = "ERROR" if item.get("error") else ("WARN" if issues else "OK")
        lines.append(f"| `{item.get('file', '')}` | {len(issues)} | {status} |")

    lines.extend(["", "## 详细结果", ""])

    for item in report:
        file_name = item.get("file", "")
        issues = ensure_list(item.get("issues"))
        lines.append(f"### `{file_name}`")
        lines.append("")

        if item.get("error"):
            lines.append("```text")
            lines.append(str(item["error"]).strip())
            lines.append("```")
            lines.append("")
            continue

        if not issues:
            lines.append("- 未发现 `checkcode` 报警。")
            lines.append("")
            continue

        for issue in issues:
            line_no = issue.get("line", "?")
            col_no = issue.get("column", "?")
            issue_id = issue.get("id", "NO_ID")
            message = issue.get("message", "").strip()
            lines.append(f"- 行 `{line_no}` 列 `{col_no}` [`{issue_id}`]：{message}")
        lines.append("")

    if stdout.strip() or stderr.strip():
        lines.extend(["## MATLAB 调用输出", ""])
        if stdout.strip():
            lines.append("### stdout")
            lines.append("")
            lines.append("```text")
            lines.append(stdout.strip())
            lines.append("```")
            lines.append("")
        if stderr.strip():
            lines.append("### stderr")
            lines.append("")
            lines.append("```text")
            lines.append(stderr.strip())
            lines.append("```")
            lines.append("")

    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    config = workflow_config.load_config(args.config)
    timeout = workflow_config.get_int(
        config, "matlab_timeout_seconds", args.timeout, minimum=1
    )
    max_files = workflow_config.get_int(config, "matlab_max_files", args.max_files, minimum=1)
    allow_large_scan = (
        args.allow_large_scan
        or workflow_config.get_bool(config, "allow_large_matlab_scan")
    )
    files, scan_targets = expand_matlab_targets(
        args.targets, max_files, allow_large_scan
    )

    matlab_bin = resolve_matlab_executable(args.matlab)
    report, stdout, stderr = run_checkcode(matlab_bin, files, timeout)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        format_markdown(report, scan_targets, stdout, stderr),
        encoding="utf-8",
    )

    print(
        f"MATLAB check complete. Files: {len(report)}. "
        f"Issues: {issue_count(report)}. Report: {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
