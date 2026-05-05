# Claude Code 实施包

- 任务名：`{{TASK_NAME}}`
- 任务 ID：`{{TASK_ID}}`
- 目标代码根目录：`{{CODE_ROOT}}`
- 最大自动迭代轮次：`{{MAX_ROUNDS}}`

> 自动调用入口：`python workflow/scripts/run_agent_cli.py claude-implement "workflow/tasks/{{TASK_ID}}"`
> 
> CLI 固定配置：`Claude Code CLI + default model + effort=max`

## 1. 必读文件

1. `input/00_requirement.md`
2. `input/01_codebase_snapshot.md`
3. `handoff/10_codex_execution_plan.md`

## 2. 执行要求

1. 仅实现 `10_codex_execution_plan.md` 中明确批准的改动。
2. 不得扩大需求范围，不得顺手重构无关逻辑。
3. 如果发现计划与真实代码冲突，先在本文件“阻塞项”中记录，再做最小必要调整。
4. 修改 MATLAB 代码后，必须运行基础静态检查。

## 3. 静态检查命令

静态检查调用顺序必须严格遵守以下优先级：

1. 先检测当前 agent 是否已装配 **MATLAB MCP**。
2. 如果有 MATLAB MCP，只允许尝试 **1 次**；若出现工具错误、会话错误、超时或无结果，必须立即回退到下面的本地脚本，不允许在同一轮继续重试坏掉的 MCP。
3. 如果没有 MATLAB MCP，再回退到下面的本地脚本。
4. 本地脚本解析 MATLAB 的顺序是：`--matlab` 参数 > `MATLAB_EXE` 环境变量 > PATH 中的 `matlab`。
5. 本地脚本默认只应接收**本轮实际改动的 MATLAB 文件**；禁止默认传入整个代码根目录。
6. 如果 MATLAB MCP 不可用，且本地也找不到 MATLAB，则立刻在“阻塞项”中记录，停止宣称本轮已完成。
7. 若本轮结束后已达到 `{{MAX_ROUNDS}}` 轮上限，必须停止继续推进下一轮 agent 修复。

```powershell
python workflow/scripts/run_matlab_check.py `
  "C:\path\to\changed_file_1.m" `
  "C:\path\to\changed_file_2.m" `
  --output "workflow/tasks/{{TASK_ID}}/reports/30_matlab_check_report.md"
```

如果确实需要扫子目录或超过默认文件上限，必须显式加 `--allow-large-scan`，并在“与计划不一致之处”中说明原因。

## 4. 实施记录

### 4.1 实际改动文件

1. [填写]

### 4.2 与计划不一致之处

1. [填写；如无则写“无”]

### 4.3 阻塞项

1. [填写；如无则写“无”]

### 4.4 自测说明

1. MATLAB `checkcode` 是否已运行：[是/否]
2. 本轮使用的检查路径：[MATLAB MCP / 本地脚本 + matlab -batch / 未执行]
3. 其他手工检查或基础测试：[填写]

## 5. 交回 Codex 复审前的说明

请 Codex 重点检查：

1. 是否偏离需求。
2. 是否存在条件分支遗漏。
3. 是否存在变量名、维度、索引、缺测值处理上的逻辑错误。
4. `reports/30_matlab_check_report.md` 中的问题是否需要阻断合入。
