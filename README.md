# Local Multi-Agent MATLAB Workflow

本目录提供一套本地文件驱动的多 Agent 协作流程，用于把 MATLAB 需求从“需求文档”推进到“执行计划、Claude Code 实现、MATLAB 静态检查、Codex 复审、修复闭环”。

核心目标是让 Codex 负责理解、拆解和复审，让 Claude Code 负责按计划修改本地代码。流程通过任务目录中的 Markdown 文件交接，便于审计、恢复和上传前排查。

## Features

- 从需求文档创建带时间戳的任务目录。
- 自动生成代码快照，作为规划输入。
- 使用 Codex CLI 生成执行计划和复审报告。
- 使用 Claude Code CLI 修改本地代码并记录实施包。
- 使用 MATLAB `checkcode` 生成基础静态检查报告。
- 通过总控脚本自动串联 `plan -> implement -> review -> fix -> review`。
- 支持 OpenAI Responses API 作为 Codex 文档阶段的 fallback。
- 所有运行产物默认写入 `workflow/tasks/<task_id>/`，并被 `.gitignore` 排除，避免上传本机路径、日志和模型输出。

## Requirements

最低要求：

- Python 3.10+
- Codex CLI，用于 `codex-plan` 和 `codex-review`
- Claude Code CLI，用于 `claude-implement` 和 `claude-fix`
- MATLAB，可选；仅当需要本地 `checkcode` 静态检查时使用

可选 API fallback：

- 设置 `OPENAI_API_KEY`
- OpenAI API 只用于 `codex-plan` / `codex-review` 文档阶段
- `claude-implement` / `claude-fix` 必须使用 Claude Code CLI，因为这两个阶段需要真实修改本地文件并执行检查命令

Windows PowerShell 示例：

```powershell
codex --help
claude --help
matlab -help
$env:OPENAI_API_KEY="your_api_key"
```

不要把 API key 写入 `workflow/config.json` 或任何仓库文件。

## Quick Start

先用 dry-run 验证本机路径、配置和命令解析：

```powershell
python workflow/scripts/run_full_workflow.py `
  --task-name "smoke test" `
  --requirement "D:\project\requirement.md" `
  --code-root "D:\project\src" `
  --dry-run
```

真实运行完整流程：

```powershell
python workflow/scripts/run_full_workflow.py `
  --task-name "my task" `
  --requirement "D:\project\requirement.md" `
  --code-root "D:\project\src"
```

继续已有任务：

```powershell
python workflow/scripts/run_full_workflow.py "workflow/tasks/<task_id>"
```

运行状态写入：

```text
workflow/tasks/<task_id>/artifacts/full_workflow_state.json
```

## Configuration

默认配置在：

```text
workflow/config.json
```

当前配置项：

```json
{
  "max_rounds": 3,
  "codex_model": "gpt-5.4",
  "codex_reasoning_effort": "high",
  "claude_model": "",
  "claude_effort": "max",
  "codex_bin": "codex",
  "claude_bin": "claude",
  "agent_backend": "cli",
  "api_fallback_enabled": true,
  "openai_api_model": "gpt-5.4",
  "openai_api_reasoning_effort": "high",
  "openai_api_timeout_seconds": 600,
  "openai_api_max_output_tokens": 12000,
  "agent_cli_timeout_seconds": 1800,
  "matlab_timeout_seconds": 300,
  "matlab_max_files": 20,
  "allow_large_matlab_scan": false,
  "code_snapshot_max_depth": 4,
  "code_snapshot_max_entries": 200,
  "key_files_max_count": 50
}
```

命令行参数优先级高于配置文件。例如：

```powershell
python workflow/scripts/run_full_workflow.py `
  "workflow/tasks/<task_id>" `
  --max-rounds 5 `
  --codex-model gpt-5.5 `
  --claude-model sonnet
```

后端选择：

- `agent_backend=cli`：优先 CLI；文档阶段 CLI 失败时，如果 `api_fallback_enabled=true`，回退 OpenAI API。
- `agent_backend=api`：`codex-plan` / `codex-review` 直接走 OpenAI API。
- `agent_backend=auto`：文档阶段优先 CLI，失败后走 API。

代码修改阶段不支持 API backend。若 `claude-implement` 或 `claude-fix` 无法运行 Claude Code CLI，流程会以 `failed_code_stage_requires_claude_cli` 停止。

## Commands

初始化任务但不自动执行：

```powershell
python workflow/scripts/bootstrap_task.py "my task" `
  --requirement "D:\project\requirement.md" `
  --code-root "D:\project\src"
```

单独运行某个阶段：

```powershell
python workflow/scripts/run_agent_cli.py codex-plan "workflow/tasks/<task_id>"
python workflow/scripts/run_agent_cli.py claude-implement "workflow/tasks/<task_id>"
python workflow/scripts/run_agent_cli.py codex-review "workflow/tasks/<task_id>"
python workflow/scripts/run_agent_cli.py claude-fix "workflow/tasks/<task_id>"
```

运行 MATLAB `checkcode`：

```powershell
python workflow/scripts/run_matlab_check.py `
  "D:\project\src\changed_file.m" `
  --output "workflow/tasks/<task_id>/reports/30_matlab_check_report.md"
```

如果 MATLAB 不在 PATH，可以设置环境变量：

```powershell
$env:MATLAB_EXE="D:\tools\MATLAB\bin\matlab.exe"
```

## Task Directory

每次任务会生成：

```text
workflow/tasks/<task_id>/
├─ TASK.md
├─ input/
│  ├─ 00_requirement.md
│  └─ 01_codebase_snapshot.md
├─ handoff/
│  ├─ 10_codex_execution_plan.md
│  ├─ 20_claude_implementation_packet.md
│  └─ 50_claude_fix_packet.md
├─ reports/
│  ├─ 30_matlab_check_report.md
│  └─ 40_codex_review_report.md
└─ artifacts/
   ├─ *_prompt.md
   ├─ *_stdout.txt
   ├─ *_stderr.txt
   └─ full_workflow_state.json
```

这些任务产物通常包含本机绝对路径、需求内容、模型输出、错误日志和代码快照，因此默认不应提交到 GitHub。

## GitHub Safety

`workflow/.gitignore` 默认忽略：

- `workflow/tasks/<task_id>/`
- `artifacts/`
- stdout/stderr 日志
- API 请求/响应摘要
- Python `__pycache__`

建议提交的内容是：

- `workflow/README.md`
- `workflow/config.json`
- `workflow/.gitignore`
- `workflow/scripts/*.py`
- `workflow/templates/*.md`
- `workflow/examples/*`
- `workflow/tasks/README.md`

如果历史任务目录已经被 Git 追踪过，需要取消追踪：

```powershell
git rm -r --cached workflow/tasks
git add workflow/tasks/README.md workflow/.gitignore
```

上传前建议扫描敏感内容：

```powershell
Get-ChildItem workflow -Recurse -File |
  Select-String -Pattern 'OPENAI_API_KEY','ANTHROPIC_API_KEY','sk-','Bearer ','<local-user-path>'
```

## Troubleshooting

`OPENAI_API_KEY is not set`

OpenAI API fallback 需要环境变量。设置后重试：

```powershell
$env:OPENAI_API_KEY="your_api_key"
```

`failed_code_stage_requires_claude_cli`

Claude Code CLI 不可用或执行失败。API fallback 不会替代代码修改阶段。确认：

```powershell
claude --help
```

Codex CLI 在受限环境报 `Access denied`

换普通 PowerShell 运行，或把 `agent_backend` 设置为 `api` / `auto`，并配置 `OPENAI_API_KEY`。注意这只覆盖文档阶段。

Codex CLI 或 Claude Code CLI 长时间无响应

流程会按 `agent_cli_timeout_seconds` 杀掉超时的 CLI 子进程，默认 1800 秒。可以在 `workflow/config.json` 中调低或调高：

```json
{
  "agent_cli_timeout_seconds": 1800
}
```

文档阶段超时后，如果允许 API fallback，会继续尝试 OpenAI API；代码修改阶段超时会停止，因为该阶段必须依赖 Claude Code CLI。

MATLAB 找不到

把 MATLAB 加入 PATH，或设置：

```powershell
$env:MATLAB_EXE="D:\tools\MATLAB\bin\matlab.exe"
```

任务通过但没有改代码

检查 `reports/40_codex_review_report.md` 和 `handoff/20_claude_implementation_packet.md`。如果需求文档为空或代码根目录为空，流程可能会产出“阻断型文档交付”，这表示流程判断正确，但业务实现条件不足。
