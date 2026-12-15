# 登录

## Sub-features

- 账号密码登录（`POST /login`），成功返回 `{token, user}` 并跳转管理端首页。
- 密码框回车即提交（`@keyup.enter="login"`），与点按钮同一路径。
- 失败时 `{code:"500", msg:"账号或密码错误"}`，HTTP 仍是 200。
- 路由守卫：未登录访问 `/manager/*` 会被踢回 `/login`。

## How to get to it (user POV)

打开 `http://localhost:5173/` 会重定向到 `/login`。左侧是品牌介绍，右侧表单两个输入框（占位「请输入账号」「请输入密码」）和一个「登 录」按钮。种子账号：`admin` / `admin`。

## Driving it with verify.mjs

```powershell
node .claude/skills/verify/scripts/verify.mjs drive login
```

脚本做四件事，全部通过才算过：

1. 打开 `/login`，等 `.login-btn` 出现；
2. 用原生 value setter + `input` 事件写入 `admin`/`admin`，点按钮（Element Plus 的 v-model 只认这个，直接改 `value` 不触发）；
3. 轮询 `location.pathname` 直到以 `/manager` 开头；
4. 读 `localStorage['xm-user']` 拿到 token，再带 `token` 头调 `GET /currentUser`，断言 `username === 'admin'`。

截图落在 `.verify/evidence/login-*/login-after.png`，`result.json` 记录每一步。

## Gotchas

- 登录态存在 `xm-user`（整个响应体），不是 `token`；只查 `localStorage.token` 会误判失败。
- 业务错误返回 HTTP 200，断言必须看 `code` 字段。
- 登录后首个页面要加载菜单和用户信息，等 `pathname` 变化比等某个 DOM 稳。
- 若 5173 打不开，先跑 `doctor`；前端 dev server 起不来时后端仍会 200，别只看后端。
