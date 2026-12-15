# Wiki 知识库

## Sub-features

- 左侧知识库空间树（`GET /wiki/space/list`）：每个知识库聚合成一个空间。
- 空间下页面列表（`GET /wiki/page/list`）：AI 聚类的页面骨架，含标题与摘要。
- 页面正文（`GET /wiki/page/detail/{id}`）：分节渲染，每节带来源片段。
- 节来源（`GET /wiki/section/sources/{id}`）：点开可看该节由哪些 slice 支撑。

## How to get to it (user POV)

登录后左侧「Wiki 知识库」。顶部是空间下拉（产品技术知识库、公司制度知识库、售后服务知识库…），左侧是页面列表，点页面右侧渲染正文与来源。

## Driving it with verify.mjs

```powershell
node .claude/skills/verify/scripts/verify.mjs drive wiki
```

断言链：

1. 登录后导航 `/manager/wiki`；
2. 等 `.wiki-space-select`，再等 `.page-item` 出现且 ≥ 1（或空态 `.el-empty`）；
3. 带 token 调 `GET /wiki/space/list`，断言非空（当前种子有 3 个空间、12 个页面）；
4. 截图。

## Gotchas

- 该接口只要求登录（`get_current_user`），不要求管理员；用 zhangsan 也能看。
- 空间树是懒加载还是首次全量，取决于实现；等 `.wiki-space-select` 和 `.page-item`，不要等 `.el-tree-node`（页面不用树组件）。
- Wiki 数据是离线脚本生成的（`scripts/wiki_offline_build.py`、`wiki_llm_compose.py`），页面空不代表接口坏，先看库里 `wiki_page` 有没有行。
- 不要在验证里点「重新生成」类按钮，那是离线任务入口。

