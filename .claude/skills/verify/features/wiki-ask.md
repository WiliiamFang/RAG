# Wiki 问答

## Sub-features

- 空间限定（可选）：`GET /wiki/space/list` 的下拉，「全部空间」走 `space_id: null`；下拉旁显示「N 页 · M 小节」。
- 提问走 `POST /wiki/ask`，SSE 三类事件：`citations`（先到）、`delta`（逐字）、`done`；`error` 只在异常时出现。
- 正文里的 `[n]` 渲染成上标，点击开「来源抽屉」：小节标题、页面、匹配分、摘录；抽屉里「在 Wiki 中打开原文」→ `/manager/wiki?page=<page_id>&sec=<section_id>`。
- 来源卡片（`.cite-item`）点开同一个抽屉；「全部展开」列出本次全部引用。
- 多轮：前端把最近 3 轮（各 600 字）作为 `history` 传回，指代类追问能接上。
- 无命中时不调模型，直接回「Wiki 里还没有覆盖这个问题的内容」，且不返回 `citations`。

## How to get to it (user POV)

登录后左侧「Wiki 知识库」→「Wiki 问答」。顶部是空间下拉和规模，左栏是空间列表，中间是对话流，底部固定输入框。
首屏给三张示例卡；提问后先出现「正在检索 Wiki 小节…」，随后正文逐字出现并带光标，答案下方是编号来源卡片和追问 chips。
点正文上标或来源卡片 → 右侧抽屉看摘录 → 「在 Wiki 中打开原文」跳原文并定位小节（闪一下）。

## Driving it with verify.mjs

```powershell
node .claude/skills/verify/scripts/verify.mjs drive wiki-ask
```

断言链（全过才算通过）：

1. 登录后打开 `/manager/wikiAsk`，等 `.ask-input textarea`；
2. 用 textarea 原生 setter 写入问题并派发 `input`；**等 `.ask-btn` 不再是 disabled 再点**（v-model 更新后按钮状态要等一帧，同一个 evaluate 里点会点在禁用按钮上）；
3. 等 `.cite-item` ≥ 1，记录每条引用文本；
4. 等 `.typing` 消失且 `.answer-body .md-body` 文本 > 40 字（模型流式结束）；
5. 点第一条来源卡片，等 `.source-drawer .drawer-body` 出现，断言摘录 ≥ 40 字；
6. 点抽屉里的「在 Wiki 中打开原文」，断言 URL 变成 `/manager/wiki` 且带 `sec`，且 `#sec-<id>` 在 DOM 里；
7. 调 `/wiki/space/list` 确认接口正常，落三张截图（回答 / 抽屉 / 原文定位）。

## Gotchas

- 后端 `POST /wiki/ask` 是 SSE，HTTP 恒为 200；失败看 `event: error` 的 message，不要只看状态码。
- 无命中场景（问语料外的问题）只发 `delta` + `done`，**没有** `citations`，前端别死等引用。
- `.cite-item` 是多条匹配，`ego_click` 这类严格选择器会报 matched N elements；脚本里用 `querySelector` 取第一条。
- 引用跳转依赖 WikiPage 的深链逻辑；如果改加载顺序，注意 `loadPages` 的自动打开第一条会抢掉深链目标（已在代码里用 `activePageId` 防住）。
- 回答耗时 2–8 秒（检索 + 可选 rerank + 生成），断言超时给到 90 秒。
- 改完 `.py` 后 uvicorn 的 StatReload 在 Windows 上偶尔卡在 “Reloading...” 不重启，改完务必 `app.ps1 stop && app.ps1 start` 再验。
- `WIKI_ANSWER` 模板必须存在且启用（`prompt_template` 表），否则接口回「没有找到编码为 WIKI_ANSWER 的 Prompt 模板」。
- 小节向量表 `wiki_section_vector` 为空时走片段兜底也能答，但引用质量会明显下降；窗口内切完文档后要跑 `scripts/wiki_section_embed.py` 重建小节向量。
