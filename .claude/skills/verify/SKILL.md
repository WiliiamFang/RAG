---
name: verify
description: Launch and drive the 高级企业知识库平台 (FastAPI RAG backend on :9090 + Vue 3 admin console on :5173) in a real headless Chrome, and capture proof for admin-console features such as login, knowledge bases, retrieval test, Wiki pages, and Wiki-based Q&A. Use whenever you need to prove this app's UI or API actually works instead of trusting unit tests.
---

# Verify: 高级企业知识库平台

A RAG knowledge-base platform. Backend is FastAPI + Tortoise ORM (`ai_rag/fastapi-app`, port 9090, MySQL `ai_rag` + PostgreSQL `ai_rag_vector`), frontend is a Vue 3 + Element Plus admin console (`ai_rag/vue`, Vite dev server on 5173). Users touch the browser console; every screen is backed by a JSON API that returns `{code, data, msg}` with HTTP 200 even on business errors.

Run every command below **from the repo root** (`D:\项目\AIGC编程网-高级企业知识库平台源码+SQL`).

## Launch

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/verify/scripts/app.ps1 start
```

This frees nothing and kills nothing: if 9090 or 5173 is already taken by a process it did not start, it stops and names the PID. It starts:

- backend: `.venv\Scripts\python.exe main.py` in `ai_rag/fastapi-app` (uvicorn with `reload=True`, so it spawns a reloader child — always kill by recorded PID with `/T`)
- frontend: `cmd /c npm run dev` in `ai_rag/vue`

Ready means **both** endpoints answer, not just that a process exists:

- `GET http://localhost:9090/docs` → 200
- `GET http://localhost:5173/` → 200 HTML containing `id="app"`

PIDs and start time are recorded in `.verify/state.json`. Logs land in `.verify/logs/backend.out.log`, `backend.err.log`, `frontend.out.log`, `frontend.err.log`. First backend start takes a few seconds (Tortoise connect + jieba warm-up); the script waits up to 120 s.

Seed data on this machine: 6 knowledge bases (206 产品技术知识库, 207 公司制度知识库, 208 售后服务知识库, 1660/1661…), 12 documents, 115 chunks, 3 QA apps, 3 retrieval strategies, admin account `admin` / `admin`. The 百炼 model config rows carry API keys, so QA/retrieval can reach the real model when the network allows.

Teardown:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/verify/scripts/app.ps1 stop
```

## Doctor

```powershell
node .claude/skills/verify/scripts/verify.mjs doctor
```

Read-only. Prints JSON: recorded PIDs alive, `/docs` and 5173 reachable, venv python present, Chrome found, MySQL 3306 / PG 5432 open. Run it first whenever a drive fails or a screenshot looks like a blank page. It never writes to the database and never starts anything.

## Drive

`verify.mjs` runs headless Chrome through the DevTools Protocol with **no npm dependencies** (Node ≥ 22 for the global `WebSocket`; this machine has v24). Each scenario logs in with `admin/admin`, asserts a user-visible end state, screenshots it, and cross-checks the same data through the API using the token from `localStorage['xm-user']`.

```powershell
node .claude/skills/verify/scripts/verify.mjs drive login
node .claude/skills/verify/scripts/verify.mjs drive knowledge-base
node .claude/skills/verify/scripts/verify.mjs drive retrieval-test
node .claude/skills/verify/scripts/verify.mjs drive wiki
node .claude/skills/verify/scripts/verify.mjs drive wiki-ask
```

What each one proves:

| scenario | user path | assertions |
|---|---|---|
| `login` | open `/login`, fill 账号/密码, click 登录 | URL moves to `/manager/home`, `xm-user` holds a token, `GET /currentUser` returns `admin` |
| `knowledge-base` | 知识库管理 table | at least one `.el-table__body tr`; `GET /knowledgeBase/selectPage` total ≥ 6 |
| `retrieval-test` | 检索测试 page | page renders the KB selector + 检索 button, no console error banner |
| `wiki` | Wiki 知识库 page | space tree renders with at least one space node |
| `wiki-ask` | Wiki 问答 page | ask a question, ≥1 `.cite-item` appears, streamed answer > 40 chars, first citation jumps to `/manager/wiki` and anchors `#sec-<id>` |

Each scenario exits non-zero on the first failed assertion and prints `{ok:false, scenario, step, error}`. Chrome is always closed on exit, success or failure.

Selectors are stable app handles: `.login-btn`, `input[type=password]`, `.el-table__body tr`, the sidebar route text. Avoid Element Plus internal class names that change between versions.

## Evidence

Every run writes to `.verify/evidence/`:

- `<scenario>-<timestamp>.png` — the end state, 1440×900, captured after assertions
- `<scenario>-<timestamp>.json` — URL, title, row counts, API payloads, and the step log

A proof is only valid if it exercises the real path (type into the form, click the button, wait for navigation) and shows the resulting state. API responses collected with the session token are the side-effect check; a screenshot alone does not prove the data. Do not use test-only endpoints or call the service layer directly.

## Cleanup

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/verify/scripts/app.ps1 stop
```

Kills only PIDs recorded in `.verify/state.json` (process tree, because uvicorn reload and npm both have children). It never kills by image name, so an unrelated `python.exe` or `node.exe` survives. Evidence under `.verify/evidence/` is never touched.

`verify.mjs` cleans its own Chrome and temp profile automatically. If a drive crashes hard, the next run reuses and then removes `.verify/chrome-profile`.

## Helpers

- `scripts/app.ps1` — `start` / `stop` / `status` (status prints the recorded PIDs and the two health URLs).
- `scripts/verify.mjs` — `doctor` and `drive <scenario>`; the Chrome/CDP layer is ~120 lines and needs no build step.

## Feature map

`features/README.md` indexes the mapped features; read the relevant file before driving. Each file names the route, the user-visible proof, and the gotchas that already burned past runs.

## Gotchas

- **Business errors are HTTP 200.** `{code:"401"}` still comes back 200; assert on `code`, never on status.
- **Auth is a custom header.** `request.js` sends `token: user.token`; login stores the whole response under localStorage key `xm-user`, not `token`.
- **uvicorn reload** means the process listening on 9090 is a child of the one you started. `taskkill /T` is required; killing the parent alone leaves the port held.
- **uvicorn reload can hang on Windows.** StatReload occasionally logs `Reloading...` and never comes back, so the old code keeps answering. After editing any `.py`, run `app.ps1 stop` then `app.ps1 start` before you trust a drive result.
- **Use `localhost`, not `127.0.0.1`, for the frontend.** On this machine Vite binds `::1` only, so `http://127.0.0.1:5173` refuses the connection while `http://localhost:5173` answers 200. The scenarios in `verify.mjs` already use `localhost`; any manual probe that fails on 127.0.0.1 is not an app bug.
- **Chinese text + PowerShell 5.1**: console rendering can look garbled; assert on JSON fields, not on printed Chinese.
- **5173 may bind IPv6**; `http://localhost:5173` is the tested URL, `127.0.0.1` may fail.
- **Do not run parse/split/vectorize in a proof.** They mutate the seed database and call the embedding API; the mapped journeys stop at read-only screens unless the task explicitly covers the pipeline.

