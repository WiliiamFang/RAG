# Feature map

Verification entry points for the admin console. Each file answers, from the user's side: what it is, how to reach it, how to drive it with `verify.mjs`, and what observable end state counts as proof.

| Feature | Route | Drive command | Proof |
|---|---|---|---|
| 登录 | `/login` | `drive login` | lands on `/manager/home`, token in `xm-user`, `/currentUser` = admin |
| 知识库管理 | `/manager/knowledgeBase` | `drive knowledge-base` | table rows render, `/knowledgeBase/selectPage` total ≥ 6 |
| 检索测试 | `/manager/retrievalTest` | `drive retrieval-test` | KB selector + 检索 controls render |
| Wiki 知识库 | `/manager/wiki` | `drive wiki` | space tree renders, `/wiki/space/list` non-empty |
| Wiki 问答 | `/manager/wikiAsk` | `drive wiki-ask` | 流式增长（1 秒内字数上涨）、6 条引用、来源抽屉、跳回原文 |
| Wiki 运行记录 | `/manager/wikiRun` | `drive wiki-ask`（末段） | 列表有记录，链路抽屉 ≥ 4 步时间线 |
| Wiki 问答 | `/manager/wikiAsk` | `drive wiki-ask` | ≥1 citation chip, streamed answer > 40 chars, citation jumps to `/manager/wiki?page=..&sec=..` and anchors the section |

Unmapped but present (drive them only when the task covers them): 文档管理 (`/manager/knowledgeDocument`), 片段管理, 切分策略, 召回调试, AI 模型配置, Prompt 模板, 工具中心, 工具调用日志, 问答应用 (`/manager/qaApp`), 问答测试 (`/manager/qaChat`), 对话日志, 用户管理.

Read-only by design: parse / split / vectorize / delete mutate the seed database and call external model APIs. A journey that needs them is a pipeline test, not a UI proof — do not weaken the seed data to make one pass.
