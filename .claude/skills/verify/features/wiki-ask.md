# Wiki 问答

## Sub-features

- 空间限定（可选）：`GET /wiki/space/list` 的下拉，「全部空间」走 `space_id: null`。
- 提问走 `POST /wiki/ask`，SSE 三类事件：`citations`（先到）、`delta`（逐字）、`done`。
- 引用点击 → `/manager/wiki?page=<page_id>&sec=<section_id>`，WikiPage 切空间、开页面、滚到小节并闪一下。
- 无命中时不调模型，直接回「Wiki 里还没有覆盖这个问题的内容」。

## How to get to it (user POV)

登录后左侧「Wiki 知识库」→「Wiki 问答」。页面上是空间下拉、问题输入框（回车即提交）、三个示例标签。
回答区先出现「引用 N 个小节」的编号条，再流式吐正文；点任一条跳到 Wiki 页面并定位小节。

## Driving it with verify.mjs

```powershell
node .claude/skills/verify/scripts/verify.mjs drive wiki-ask
```

断言链（全过才算通过）：

1. 登录后打开 `/manager/wikiAsk`，等 `.ask-input textarea`；
2. 用 textarea 原生 setter 写入问题并点 `.ask-btn`（Vue v-model 只认 input 事件）；
3. 等 `.cite-item` ≥ 1，记录每条引用文本；
4. 等 `.typing` 消失且 `.answer-body .md-body` 文本 > 40 字（模型流式结束）；
5. 点第一条引用，断言 URL 变成 `/manager/wiki` 且带 `sec`，且 `#sec-<id>` 在 DOM 里；
6. 调 `/wiki/space/list` 确认接口正常，落两张截图。

## Gotchas

- 后端 `POST /wiki/ask` 是 SSE，HTTP 恒为 200；失败看 `event: error` 的 message，不要只看状态码。
- 无命中场景（问语料外的问题）只发 `delta` + `done`，**没有** `citations`，前端别死等引用。
- 引用跳转依赖 WikiPage 的深链逻辑；如果改加载顺序，注意 `loadPages` 的自动打开第一条会抢掉深链目标（已在代码里用 `activePageId` 防住）。
- 回答耗时 2–8 秒（检索 + 可选 rerank + 生成），断言超时给到 90 秒。
- 改完 `.py` 后 uvicorn 的 StatReload 在 Windows 上偶尔卡在 “Reloading...” 不重启，改完务必 `app.ps1 stop && app.ps1 start` 再验。
- `WIKI_ANSWER` 模板必须存在且启用（`prompt_template` 表），否则接口回「没有找到编码为 WIKI_ANSWER 的 Prompt 模板」。
