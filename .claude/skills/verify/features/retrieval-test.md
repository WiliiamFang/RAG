# 检索测试

## Sub-features

- 选知识库（`GET /retrieval/knowledgeBases`）、选检索策略（`GET /retrieval/strategies`）。
- 输入问题后调 `POST /retrieval/search`，返回召回片段、分数、来源文档与页码。
- 是纯读接口：不写库、不改片段，只产生一次向量/BM25 查询。

## How to get to it (user POV)

登录后左侧「检索测试」。页面上有知识库下拉、策略下拉、问题输入框和「检索」按钮；结果区按分数列出片段。

## Driving it with verify.mjs

```powershell
node .claude/skills/verify/scripts/verify.mjs drive retrieval-test
```

这条场景只证明**页面可用**：登录后导航到 `/manager/retrievalTest`，断言正文含「检索」且至少渲染出一个 `.el-select`，然后截图。不代点「检索」，因为那会调用百炼 embedding（外网 + 计费），属于流水线验证而不是 UI 验证。

要连着检索一起验，手工在页面里选「产品技术知识库」+「进阶-混合」，输入「GTE-3000 的保修期是多久」，看结果区是否出现片段；接口形态是 `{code:"200", data:{records:[...]}}`。

## Gotchas

- `/retrieval/*` 全部要求管理员，普通账号 403。
- 没有配置可用的向量模型时，页面能开但检索会报「未配置向量模型」；这是环境问题不是 UI bug，先看「AI 模型配置」。
- 检索耗时 1–5 秒（embedding + 可选 rerank），不要用 1 秒超时断言。
- 检索策略 `is_default` 只能有一条，切默认会连带改库里的其他行。
