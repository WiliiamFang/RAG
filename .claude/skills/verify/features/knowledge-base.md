# 知识库管理

## Sub-features

- 列表：按名称、状态分页查询（`GET /knowledgeBase/selectPage`，参数 `name/status/page_num/page_size`）。
- 新建 / 编辑弹窗（`POST /knowledgeBase/add`、`PUT /knowledgeBase/update`），绑定切分策略与向量模型。
- 删除与批量删除（`DELETE /knowledgeBase/delete/{id}`），有文档的知识库会被服务层拒绝。
- 行内展示：名称、描述、文档数、切分策略、状态。

## How to get to it (user POV)

登录后左侧菜单「知识库管理」。表格第一列是知识库名称，右上角有「新增」按钮，行尾有编辑/删除。种子数据里能看到 206 产品技术知识库、207 公司制度知识库、208 售后服务知识库等。

## Driving it with verify.mjs

```powershell
node .claude/skills/verify/scripts/verify.mjs drive knowledge-base
```

断言链：

1. 复用登录步骤拿到 token；
2. 直接导航 `/manager/knowledgeBase`（不点菜单，路由守卫已放行）；
3. 等 `.el-table__body tr` 数量 ≥ 1，并取首行文本作为证据；
4. 带 token 调 `/knowledgeBase/selectPage?page_num=1&page_size=5`，断言 `data.total >= 6`。

表格渲染出来但接口 total 对不上，说明前端走了缓存或 mock——以接口为准。

## Gotchas

- 列表接口要求管理员：普通账号（zhangsan）会得到 `code:"403"`，但页面仍 200。
- 删除是真实级联：不要为了看确认框真删种子知识库，服务层会拦「有文档」的情况，但空库会被直接删掉。
- 分页参数名是 `page_num` / `page_size`，不是 `pageNum`；写错会静默回默认值。
- 表格首行文本含中文，控制台打印乱码不代表断言失败，断言看数量与 code。
