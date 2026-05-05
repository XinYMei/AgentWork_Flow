# Codex 复审报告

- 任务名：`{{TASK_NAME}}`
- 任务 ID：`{{TASK_ID}}`
- 复审对象代码根目录：`{{CODE_ROOT}}`
- 最大自动迭代轮次：`{{MAX_ROUNDS}}`

> 自动调用入口：`python workflow/scripts/run_agent_cli.py codex-review "workflow/tasks/{{TASK_ID}}"`
> 
> CLI 固定配置：`Codex CLI + model=gpt-5.4 + reasoning=high`

## 1. 复审输入

1. `input/00_requirement.md`
2. `handoff/10_codex_execution_plan.md`
3. `handoff/20_claude_implementation_packet.md`
4. `reports/30_matlab_check_report.md`
5. 本轮变更代码

## 2. 结论

- 状态：`[通过 / 需修改 / 阻断]`
- 总结：[填写]

## 3. 发现的问题

按严重程度排序，必须具体到文件、函数和行为。

| 严重度 | 文件/函数 | 问题描述 | 影响 | 建议 |
|--------|-----------|----------|------|------|
| [P0/P1/P2] | [填写] | [填写] | [填写] | [填写] |

## 4. 与需求/计划的一致性检查

1. 已满足：[填写]
2. 未满足：[填写]
3. 有歧义项：[填写]

## 5. 静态检查结果判读

1. `checkcode` 报警是否真实构成风险：[填写]
2. 哪些只是风格提醒，哪些是潜在 bug：[填写]

## 6. 基础测试与逻辑验证建议

1. [填写]
2. [填写]

## 7. 下一步动作

如果未通过，请同步填写 `handoff/50_claude_fix_packet.md`，要求修复动作可直接执行，不要只给抽象意见。若当前已达到 `{{MAX_ROUNDS}}` 轮上限，则状态必须改为 `阻断`，不得继续追加新一轮修复循环。
