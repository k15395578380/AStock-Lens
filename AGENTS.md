# AStock Lens — 智能体入口

任何智能体（dakang / Devin / Pi / Codex / Monk-coding / Gemini 等）改本仓库前，先读这两份：

1. `PROJECT_RULES.md` — 项目硬规则（数据源专一、故障上报、新闻归因、模块化）。
2. `docs/AGENT_WORKFLOW.md` — 协作流程全文。

铁律速记：

- 先建工单 Issue，再开独立分支 `agent/<智能体>/<工单号>-<slug>`，禁止直推 `main`。
- 提交标题 Conventional Commits，正文尾部必填 trailer：`Agent: <智能体>`、`Issue: #<工单号>`。
- 一工单一分支一 PR；PR 写 `Closes #<工单号>`，附测试命令与结果。
- 合并前 tai 评审，执行者和协调员不自合。
- 优先级：数据真实准确 > 能自我证伪 > 前端 UI。数据不过质检，不出结论。
- 密钥、Token、Cookie、个人数据永不进仓库；误提交立刻报 tai。
