# Claude Code 修复包

- 任务名：`{{TASK_NAME}}`
- 任务 ID：`{{TASK_ID}}`
- 目标代码根目录：`{{CODE_ROOT}}`
- 最大自动迭代轮次：`{{MAX_ROUNDS}}`

> 自动调用入口：`python workflow/scripts/run_agent_cli.py claude-fix "workflow/tasks/{{TASK_ID}}"`
> 
> CLI 固定配置：`Claude Code CLI + default model + effort=max`

## 1. 修复背景

- 来源报告：`reports/40_codex_review_report.md`
- 本轮目标：修复复审中指出的问题，不新增范围外改动。

## 2. 必修问题

### 问题 1

- 文件/函数：
- 根因：
- 需要修改的行为：
- 不可改变的现有行为：
- 完成标准：

### 问题 2

- 文件/函数：
- 根因：
- 需要修改的行为：
- 不可改变的现有行为：
- 完成标准：

## 3. 修复顺序

1. [填写]
2. [填写]
3. [填写]

## 4. 修复后必须执行

1. 优先检测当前 agent 是否有 MATLAB MCP；若有，只允许尝试 1 次 MATLAB MCP。
2. 若 MATLAB MCP 调用失败、超时或无结果，必须立即回退到 `python workflow/scripts/run_matlab_check.py ...`，禁止在同一轮继续重试坏掉的 MCP。
3. 本地脚本解析 MATLAB 的顺序是：`--matlab` 参数 > `MATLAB_EXE` 环境变量 > PATH 中的 `matlab`。
4. 本地脚本默认只检查本轮实际改动的 MATLAB 文件；禁止默认扫描整个代码根目录。
5. 若 MATLAB MCP 不可用且本地 MATLAB 也不存在，则立刻标记为阻塞，不能继续宣称修复完成。
6. 若当前已达到 `{{MAX_ROUNDS}}` 轮上限，则必须停止继续追加新一轮修复循环。
7. 更新 `reports/30_matlab_check_report.md`。
8. 在 `handoff/20_claude_implementation_packet.md` 追加本轮改动记录。

## 5. 交回 Codex 时需要说明

1. 每个问题是否已经修复。
2. 是否引入新的限制或待确认项。
