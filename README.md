# 高级企业知识库平台 · RAG + Agentic RAG + Wiki

一个面向企业的知识库问答平台：把企业文档解析、切分、向量化，然后提供三种“把知识用起来”的方式——经典 RAG 问答、带条件图与兜底的 Agentic RAG、以及由知识片段聚类生成的 Wiki 知识页，并配套检索调试台、评测体系和完整的运行记录回放。

项目默认绑定阿里百炼（DashScope）模型，业务数据在 MySQL，向量在 PostgreSQL + pgvector。

---

## 目录

- [能做什么](#能做什么)
- [技术栈](#技术栈)
- [目录结构](#目录结构)
- [环境要求](#环境要求)
- [快速开始](#快速开始)
- [关键配置](#关键配置)
- [从零跑通一个问答应用](#从零跑通一个问答应用)
- [Wiki 知识库](#wiki-知识库)
- [测试](#测试)
- [常见问题](#常见问题)
- [文档与素材](#文档与素材)
- [已知边界](#已知边界)

---

## 能做什么

| 模块 | 能力 | 入口 |
| --- | --- | --- |
| 知识库管理 | 多格式文档解析（PDF / Word / Excel / TXT / Markdown / 图片 OCR）、切分策略、向量化、片段与任务进度 | 知识库管理 |
| 问答应用 | 应用绑定知识库与检索策略，支持流式回答、引用出处、点赞点踩 | 问答应用 / 对话 |
| 经典 RAG | 向量检索、BM25、混合检索 + RRF、阈值过滤、重排、多查询改写、父块回填、HyDE | 检索策略 |
| Agentic RAG | LangGraph 条件图：改写 → 检索 → 相关性评分 → 生成 → 幻觉检查，评分不通过重试检索或改写，超限兜底；最多 10 步、3 次检索、2 次重生成 | 问答（agent_enabled） |
| 运行回放 | 每次 Agent 运行的步骤、工具调用、耗时与 token 明细 | Agent 运行记录 |
| 检索调试台 | 同一问题多策略召回对比，定位是检索问题还是评分 Prompt 问题 | 检索调试 |
| 评测体系 | 评测集、评测用例、评测任务、报告，含 precision@k、引用支撑度等指标 | 效果评测 |
| Wiki | 片段向量聚类 → 页面骨架 → LLM 成稿 → 去重润色，管理台浏览并回溯原文 | Wiki 知识库 |
| Wiki 问答 | 以 Wiki 小节为证据单位问答：片段只用于定位小节，逐字流式输出，回答引用小节并可跳回原文，无命中不编造 | Wiki 问答 |
| Wiki 运行记录 | 每次 Wiki 问答落一条运行 + 步骤：检索 → 选证 → 上下文 → Prompt → 生成，能看到每一环的入参与返回 | Wiki 运行记录 |
| 系统管理 | 用户、角色、菜单、AI 模型配置、Prompt 模板、Agent 工具注册 | 系统管理 / AI 配置 |

---

## 技术栈

**后端**：FastAPI 0.141、Tortoise ORM 1.1、MySQL 8、PostgreSQL + pgvector、LangGraph 1.2、LangChain 1.4、rank-bm25 + jieba、PyMuPDF / pdfplumber / python-docx / openpyxl、RapidOCR、SSE

**前端**：Vue 3.4、Vite 5、Element Plus 2.8、ECharts 5、marked + DOMPurify、wangEditor

**模型**：`qwen-plus`（对话）、`text-embedding-v4`（向量，1024 维）、`gte-rerank-v2`（重排）

---

## 目录结构

```text
.
├── ai_rag/
│   ├── fastapi-app/              # 后端
│   │   ├── ai/                   # 解析/切分/向量库/检索/重排/改写/LangGraph/评测
│   │   ├── api/                  # 路由，包扫描自动注册
│   │   ├── service/              # 业务逻辑
│   │   ├── models/               # Tortoise 模型
│   │   ├── common/               # Result、分页、异常、鉴权
│   │   ├── scripts/              # Wiki 生成与数据脚本
│   │   ├── tests/                # pytest（196 条）
│   │   ├── settings.py           # MySQL / pgvector / JWT 配置
│   │   ├── main.py               # 入口，9090
│   │   └── requirements.txt
│   └── vue/                      # 前端，5173
│       ├── src/views/            # 31 个页面路由
│       ├── .env.development      # VITE_BASE_URL=http://localhost:9090
│       └── package.json
├── ai_rag.sql                    # MySQL：业务表 + 演示数据
├── ai_rag_vector.sql             # PostgreSQL：片段向量
├── ai_rag_wiki.sql               # MySQL：Wiki 表 + qa_app.wiki_mode
├── ai_rag_wiki_vector.sql        # PostgreSQL：Wiki 小节向量
├── SQL脚本说明文档.md             # 数据库导入的详细步骤
├── docs/                         # 复刻流程、决策库等文档
├── site/                         # 项目学习站点（含讲解视频）
└── picture/                      # 架构图与页面截图
```

---

## 环境要求

- Windows 10/11（开发环境；Linux/macOS 只需换虚拟环境激活命令）
- Python 3.12+
- Node.js 18+
- MySQL 8.x（端口 3306）
- PostgreSQL 14+ 并安装 **pgvector** 扩展（端口 5432）

> 没有 pgvector 时导入向量脚本会报 `type "vector" does not exist`。

---

## 快速开始

### 1. 导入数据库

MySQL（业务库）：

```sql
CREATE DATABASE ai_rag DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

进入 `ai_rag` 库后依次执行：

```text
ai_rag.sql          -- 25 张业务表 + 演示数据
ai_rag_wiki.sql     -- Wiki 表（含问答运行记录 wiki_ask_run / wiki_ask_step），并给 qa_app 增加 wiki_mode 列
```

PostgreSQL（向量库）：

```sql
CREATE DATABASE ai_rag_vector;
```

进入 `ai_rag_vector` 库后依次执行：

```text
ai_rag_vector.sql        -- pgvector 扩展 + 向量表 + 110 条演示向量
ai_rag_wiki_vector.sql   -- Wiki 小节向量表
```

两个库通过 `knowledge_chunk.id = knowledge_chunk_vector.chunk_id` 关联（不建外键，由应用层维护）。

### 2. 启动后端

```powershell
cd ai_rag/fastapi-app
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

- 服务地址：<http://localhost:9090>
- 接口文档：<http://localhost:9090/docs>
- 首次启动会预热 jieba 词典，日志里有一两秒停顿属正常

### 3. 启动前端

```powershell
cd ai_rag/vue
npm install
npm run dev
```

浏览器打开 <http://localhost:5173>。开发环境通过 `.env.development` 指向 `http://localhost:9090`，后端已开启 CORS。

生产构建：

```powershell
npm run build
npm run preview
```

### 4. 填模型 Key 并登录

数据库里的三条模型配置**只预置了地址与模型名，API Key 为空**。登录管理端后到【AI 配置 → AI模型配置】把三条都填上真实 Key：

| 配置 | 类型 | 协议 | 地址 | 模型 |
| --- | --- | --- | --- | --- |
| 百炼对话模型配置 | 对话 | OpenAI 兼容 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 百炼向量模型配置 | 向量 | OpenAI 兼容 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `text-embedding-v4` |
| 百炼重排模型配置 | 重排 | DashScope 原生 | `https://dashscope.aliyuncs.com/api/v1` | `gte-rerank-v2` |

演示账号：

| 账号 | 密码 | 角色 |
| --- | --- | --- |
| `admin` | `admin` | 平台管理员 |
| `zhangsan` | `123456` | 普通用户 |
| `lisi` | `123456` | 普通用户 |

---

## 关键配置

**`ai_rag/fastapi-app/settings.py`**

```python
# MySQL 业务库
"host": "localhost", "port": 3306, "database": "ai_rag",
"user": "root", "password": "123456"

# PostgreSQL 向量库
PGVECTOR = {"host": "localhost", "port": 5432, "database": "ai_rag_vector",
            "user": "postgres", "password": "123456", "dimension": 1024}
```

三处维度必须一致：`settings.py` 的 `dimension`、向量表的 `vector(1024)`、向量模型的实际输出维度。换向量模型要重新向量化全部片段，否则新旧向量不在同一空间。

**`ai_rag/vue/.env.development`**

```bash
VITE_BASE_URL='http://localhost:9090'
```

后端地址变了改这里，不要改 `src/utils/request.js`。

---

## 从零跑通一个问答应用

1. 【知识库管理】新建知识库
2. 【文档管理】上传文档 → 解析 → 切分（可选父子分块）→ 向量化，任务进度在文档行内
3. 【检索策略】新建策略：top_k、相似度阈值、是否混合检索 / 重排 / 多查询改写 / 父块回填
4. 【问答应用】新建应用，绑定知识库与检索策略；需要多步推理时打开 Agent 开关
5. 【对话】提问，查看流式回答与引用出处；Agent 应用可打开运行记录看每一步
6. 回答不准时去【检索调试】对比多策略召回，判断是检索问题还是评分 Prompt 问题
7. 【效果评测】建评测集、跑任务、看报告，用数据回归调参

---

## Wiki 知识库

Wiki 不是手写的，而是从已有片段“长”出来的：先按向量相似度把片段聚成主题页，再由大模型把散乱片段改写成可读页面，最后去重润色。

```powershell
cd ai_rag/fastapi-app

# 1. 聚类生成页面骨架（产出 _wiki_out/kb<id>/index.json 与 Markdown 预览）
.\.venv\Scripts\python.exe scripts/wiki_offline_build.py --kb 208 --threshold 0.55

# 2. 骨架入库（自动建/更新 wiki_space，可按 kb 重复执行）
.\.venv\Scripts\python.exe scripts/wiki_seed_import.py --kb 208

# 3. LLM 成稿（--space 是 wiki 空间 id，不是知识库 id）
.\.venv\Scripts\python.exe scripts/wiki_llm_compose.py --space 1

# 4. 去重润色 + 同步覆盖率统计
.\.venv\Scripts\python.exe scripts/wiki_polish.py --space-id 1
```

管理台入口：`/manager/wiki`。页面支持空间切换、页面树、逐节正文渲染、出处折叠与“查看原文”。

Wiki 建好之后可以直接问：入口 `/manager/wikiAsk`（管理台「Wiki 知识库 → Wiki 问答」）。它和经典 RAG 的区别是**证据单位**——

| | 经典 RAG | Wiki 问答 |
|---|---|---|
| 检索对象 | chunk | 小节向量（chunk 只用来兜底定位） |
| 送进模型的证据 | 命中的片段原文 | 命中的 Wiki 小节（上限 6 节、单页最多 3 节、9000 字） |
| 引用 | 片段 + 原文页码 | 页面 · 小节，点击开来源抽屉，再跳回页面并定位 |
| 多轮 | 会话历史 | 最近 3 轮（各 600 字）随问题一起送模型，指代能接上 |
| 答不了时 | 交给自己判断 | 小节得分低于 0.40 直接回“Wiki 未覆盖”，不调模型 |

接口是 `POST /wiki/ask`（SSE：`citations` → `delta` → `done`），实现见 `service/wiki_qa_service.py`；单测覆盖正文截断、上下文预算、引用对齐。

回答页按商业 Wiki 产品的阅读路径做：首屏示例卡 → 检索态 → 逐字输出 + 光标 → 编号来源卡片 / 正文上标 → 右侧来源抽屉（摘录 + 匹配分 + “在 Wiki 中打开原文”）→ 追问 chips / 复制 / 重新生成 / 停止。参考的是 Perplexity 的编号引用与来源卡、Notion AI 的块级跳转、Dify 的引用分段详情；没有照搬需要额外数据的“证据高亮”和“置信度徽标”。

每次问答都会落 `wiki_ask_run` + `wiki_ask_step`，入口 `/manager/wikiRun`（「Wiki 知识库 → Wiki 运行记录」），形状对齐 Agent 运行记录：列表看状态 / 引用节数 / 召回片段 / 资料字数 / 首字延迟，抽屉里是六步时间线（retrieve → select → context → prompt → generate → done），每步入参与返回都可展开；回答页的「查看链路」直接带 `run` 参数跳过来。

> 表结构：`ai_rag_wiki.sql` 末尾的 `wiki_ask_run` / `wiki_ask_step` 用 `CREATE TABLE IF NOT EXISTS`，重复执行不会清空历史记录。已有库单独升级可跑 `scripts/wiki_ask_trace_schema.py`。

### 成本核算

每次模型调用都会由 `ai/usage.py` 从 LangChain 回调里取 usage（输入 / 缓存命中 / 输出），再交给 `ai/pricing.py` 按 DeepSeek 官网价换算成钱：

| 模型 | 缓存命中（元/百万） | 缓存未命中（元/百万） | 输出（元/百万） |
|---|---|---|---|
| deepseek-flash | 0.02（高峰 0.04） | 1（高峰 2） | 4（高峰 8） |
| deepseek-v4-pro | 0.15（高峰 0.30） | 4.5（高峰 9） | 13.5（高峰 27） |

高峰指北京时间周一至周五 9:00–12:00、14:00–18:00，其余时段按闲时价；项目实际跑的是 `qwen-plus`，不在 DeepSeek 价目表里，所以统一按 `deepseek-flash` 价估算并在页面上标注“按 DeepSeek 官网价估算”。

落库字段：`agent_run` / `agent_step` / `wiki_ask_run` / `wiki_ask_step` 都带 `prompt_tokens`、`completion_tokens`、`cached_tokens`、`cost`、`model_name`；`wiki_page` 另有 `build_prompt_tokens` / `build_completion_tokens` / `build_cost`，记录这页在生成时花了多少。查询时按 `model_name` 与时间判断当时是高峰还是闲时——计费发生在写入那一刻。

页面上的读法：

- Agent 运行记录：列表有「输入/输出」和「价格（元）」两列，抽屉头部是这次运行的总账，时间线里每个真正调了模型的步骤单独标 `tokens / ¥`（检索类步骤没有 token）。
- Wiki 运行记录：列表「调用+知识库」两笔钱并列，抽屉里拆成 `本次调用` + `知识库写入` + `合计`，生成步骤单独标价；回答页的答案卡也直接显示 `¥本次 + 知识库 ¥ + tokens`。

已有历史页面可以跑 `scripts/wiki_build_cost_backfill.py` 按字数估算回填（标 `build_source='估算'`），新页面由 `scripts/wiki_llm_compose.py` 在生成时写入实测值。

覆盖率的分母只统计**已向量化**的片段：父子分块产生的父块按设计不向量化，若把它们算进去，覆盖率会永远停在 79% 左右。

---

## 测试

```powershell
cd ai_rag/fastapi-app
.\.venv\Scripts\python.exe -m pytest -q
```

- 206 条用例，覆盖登录鉴权、知识库、检索、SSE、Agent 运行、Wiki 问答与成本核算、评测等
- 测试直接连开发库，`tests/conftest.py` 用统一标记 `单元测试专用` 区分并自动清理测试数据，跑之前不要指向生产库
- Windows 下测试与向量检索都要求 Selector 事件循环，`main.py` 已显式指定 `loop_factory`

---

## 常见问题

**后端启动报 `Psycopg cannot use the 'ProactorEventLoop'`**
Windows 默认事件循环与 psycopg 异步模式不兼容。`main.py` 已用 `loop_factory` 固定为 `SelectorEventLoop`；若自己写脚本调 `asyncio.run`，同样要设置该策略。

**导入向量脚本报 `type "vector" does not exist`**
PostgreSQL 没装 pgvector 扩展。

**`ai_rag.sql` 执行报“没有选中数据库”**
脚本不含 `CREATE DATABASE`，要先建 `ai_rag` 库并进入该库再执行。

**登录后页面空白 / 接口全 404**
先看 `http://localhost:9090/docs` 是否可访问，再确认 `.env.development` 的 `VITE_BASE_URL` 与后端端口一致。

**5173 端口起不来或页面加载旧代码**
Windows 上 `localhost` 可能解析到 `::1`，旧的 vite 进程和新进程各占一个协议栈。用 `Get-NetTCPConnection -LocalPort 5173` 找到监听进程并结束，确认只保留一个。

**回答说“没有检索到资料”**
依次检查：片段向量化状态是否「已完成」→ 检索策略阈值是否过高 → 应用是否绑定了正确的知识库与策略 → 模型 API Key 是否可用。

---

## 文档与素材

- 管理台 →「工程 · 实现说明」：Wiki 主线与多模态 P1 的代码走读页，按「文件 → 关键代码 → 为什么这么写」组织，随代码维护。

- [SQL脚本说明文档.md](SQL脚本说明文档.md)：两个数据库的导入步骤、表清单、Key 配置与排错
- [docs/vibe-replay/](docs/vibe-replay/)：从成品源码反推的“从零 Vibe Coding”复刻流程、证据与决策记录
- [docs/decision-kb/](docs/decision-kb/)：知识库相关设计决策
- [site/index.html](site/index.html)：项目学习站点，含架构分层、章节讲解、数据库表结构与讲解视频（`site/assets/video/`）
- [picture/](picture/)：项目结构图与页面截图

---

## 已知边界

- 这是教学/演示项目：文件上传下载接口未做鉴权，CORS 放开，JWT 密钥写在配置文件里，上线前需要逐项收紧
- 两个数据库之间没有外键，一致性由应用层维护；Wiki 与知识库解耦，删除知识库不会连带删除 Wiki
- `qa_app.wiki_mode` 已建列（RAG / WIKI / MIXED），主问答链路仍走 RAG 与 Agentic RAG；Wiki 目前是独立入口——`/manager/wiki` 浏览页面、`/manager/wikiAsk` 以小节为证据问答、`/manager/wikiRun` 回放问答链路，三者都不读该列
- Wiki 问答只认小节，图片、表格图、时序图没有正文，因此问不出它们承载的信息；小节得分阈值 0.40 是实测值（相关问题 0.6+，无关问题 0.30~0.35），换 embedding 模型需要重测
- Wiki 问答的链路记录是“问答时写”：`retrieve → select → context → prompt → generate → done` 六步，检索为空时没有 generate 步；运行记录只存本次快照，不回流到 Wiki 页面
- 演示数据里的向量是用 1024 维模型生成的，换模型必须整库重新向量化

## v2 多模态（feature/v2-graphrag）

v1 不动，v2 以独立包 `fastapi-app/graphrag/` 增量落在同一仓库，用开关 `ENABLE_GRAPHRAG=true` 打开；关掉后所有 v1 行为与接口不变。

```powershell
$env:ENABLE_GRAPHRAG='true'      # 默认关闭
cd ai_rag/fastapi-app
.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 9090
```

建表：`.venv\Scripts\python.exe scripts\v2_schema.py`（MySQL 的 `element_image`；向量表 `element_vector` 在首次入库时自动创建在 PG）。

管理台入口：「v2 · 多模态与图谱 → 多模态元素」：选知识库与 PDF → 抽取图片并向量化 → 文字找图 / 以图搜图。模型 Key 在「AI 模型配置」里录：类型选 `多模态嵌入模型`，协议自动切 DashScope原生，维度默认 1024；点「测试」返回「输出 N 维向量」即通。

没有素材时先跑 `.venv\Scripts\python.exe scripts\seed_v2_demo.py`，会在知识库 206 生成一份带 3 张示意图的演示 PDF。

完整边界、接口与操作步骤见 `docs/v2-boundaries.md`。
