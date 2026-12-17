<template>
  <div class="impl-page">
    <!-- 页头：说明这页的定位，避免被当成业务功能 -->
    <div class="card impl-head">
      <div>
        <h2>代码实现说明</h2>
        <p class="lead">
          写给后来改代码的人：Wiki 主线的离线/在线两条链路，以及本轮 v2 P1（多模态元素）的实现。
          每个小节按「文件 → 关键代码 → 为什么这么写」组织，注释风格与项目其他模块保持一致：解释取舍，不复述代码。
        </p>
      </div>
      <el-tag type="info" effect="plain">与代码同步维护</el-tag>
    </div>

    <el-tabs v-model="tab" class="impl-tabs">
      <!-- ================= Wiki ================= -->
      <el-tab-pane label="Wiki 主线" name="wiki">
        <div class="card">
          <h3>1. 两条链路</h3>
          <div class="flow">
            <div class="flow-row">
              <span class="flow-label">离线</span>
              <code>文档</code><i>→</i><code>碎片</code><i>→</i><code>小节向量</code><i>→</i>
              <code>按标题归并 page/section</code><i>→</i><code>LLM 两段式生成</code><i>→</i><code>润色</code>
            </div>
            <div class="flow-row">
              <span class="flow-label">在线</span>
              <code>提问</code><i>→</i><code>小节向量检索</code><i>→</i><code>阈值/配额筛选</code><i>→</i>
              <code>按小节取正文（超长截断）</code><i>→</i><code>拼上下文 + 历史</code><i>→</i><code>流式生成</code><i>→</i><code>SSE</code>
            </div>
          </div>
          <p class="note">
            离线与在线共用同一张 <code>wiki_section_vector</code>（PG），但离线写、在线读，互不阻塞；
            在线链路的检索只碰 Wiki 自己的向量表，不走 v1 的 <code>document_chunk</code>，所以 Wiki 重建不会影响问答应用。
          </p>
        </div>

        <div class="card">
          <h3>2. 文件与职责</h3>
          <el-table :data="wikiFiles" size="small" border class="file-table">
            <el-table-column prop="file" label="文件" width="250" />
            <el-table-column prop="duty" label="职责" />
            <el-table-column prop="entry" label="关键入口" width="230" />
          </el-table>
        </div>

        <div class="card">
          <h3>3. 离线：从片段到可读页面</h3>
          <p class="note">
            分四步跑，每步都能单独重跑，失败只影响自己那一步——这是为了让长流程可断点续跑，
            而不是一个大脚本从头再切一遍片段。顺序：<code>wiki_offline_build</code> →
            <code>wiki_section_embed</code> → <code>wiki_seed_import</code> → <code>wiki_llm_compose</code> → <code>wiki_polish</code>。
          </p>
          <pre class="code"><code>{{ codeWikiOffline }}</code></pre>
          <p class="note">
            <strong>为什么两段式生成：</strong>一次调用同时决定「这页叫什么、收哪些片段、每节写什么」，
            模型容易把标题写偏、把不相关的片段硬塞进来；拆成「先定页元信息、再逐节写」后，
            第二段只看自己那节的片段，串台明显减少，重生成也只需要重跑坏的那一节。
          </p>
        </div>

        <div class="card">
          <h3>4. 在线：一次提问做了什么</h3>
          <pre class="code"><code>{{ codeWikiAnswer }}</code></pre>
          <ul class="why">
            <li><strong>先写 run 再干活：</strong>链路记录要在失败时也有主键，否则前端拿不到可查的 run_no。</li>
            <li><strong>阈值 0.40：</strong>实测语料内问题最低 0.60 上下，语料外问题最高 0.33，0.40 落在空隙里；
                调高会漏召回，调低会把「天气怎么样」也当成 Wiki 问题。</li>
            <li><strong>每页最多 3 节、总量 6 节 / 9000 字：</strong>防止某一页十几节把上下文占满，
                导致回答只复述一页。</li>
            <li><strong>先发 citations 再流式：</strong>引用在前端可以先渲染，用户不用等正文出来才知道依据。</li>
          </ul>
        </div>

        <div class="card">
          <h3>5. 成本与链路记录</h3>
          <p class="note">
            生成与检索各记各的：<code>wiki_ask_step</code> 每步一行，只有真正调模型的步骤带
            <code>prompt_tokens / completion_tokens / cost</code>；知识库写入成本落在
            <code>wiki_page.build_cost</code>，回答时把命中页面历史上花过的钱累加成「知识库成本」。
            计费发生在写入那一刻，查询时按时间判断高峰/闲时，所以历史记录不会因为改价而变。
          </p>
        </div>
      </el-tab-pane>

      <!-- ================= 多模态 ================= -->
      <el-tab-pane label="多模态 P1（v2）" name="multimodal">
        <div class="card">
          <h3>1. 链路与两库分工</h3>
          <div class="flow">
            <div class="flow-row">
              <span class="flow-label">入库</span>
              <code>PDF</code><i>→</i><code>pymupdf 抽图</code><i>→</i><code>落盘 files/graphrag</code><i>→</i>
              <code>element_image（MySQL）</code><i>→</i><code>多模态向量</code><i>→</i><code>element_vector（PG）</code>
            </div>
            <div class="flow-row">
              <span class="flow-label">检索</span>
              <code>文字/图片</code><i>→</i><code>同一嵌入空间</code><i>→</i><code>1 - 余弦距离</code><i>→</i><code>缩略图 + 来源页</code>
            </div>
          </div>
          <p class="note">
            元数据放 MySQL，向量放 PG：向量列需要固定维度，放在 v1 的 MySQL 表里要么改表结构、要么牺牲维度校验；
            拆开之后 v1 的 <code>document_chunk</code> 一个字段都不用动，删除文档时按 <code>document_id</code> 清向量即可。
          </p>
        </div>

        <div class="card">
          <h3>2. 文件与职责</h3>
          <el-table :data="mmFiles" size="small" border class="file-table">
            <el-table-column prop="file" label="文件" width="270" />
            <el-table-column prop="duty" label="职责" />
            <el-table-column prop="entry" label="关键入口" width="240" />
          </el-table>
        </div>

        <div class="card">
          <h3>3. 抽图：幂等、跳过小图、模型缺失不阻塞</h3>
          <pre class="code"><code>{{ codeIngest }}</code></pre>
          <ul class="why">
            <li><strong>唯一键 (document_id, page_no, element_index) + get_or_create：</strong>
              同一份 PDF 重复抽取只更新不新增，接口可以放心重试。</li>
            <li><strong>小于 1KB 跳过：</strong>页眉线条、项目符号、公司 logo 会被当图抽出来，
              进检索只会稀释相似度。</li>
            <li><strong>没有模型也先入库：</strong>抽图是纯本地操作，不该被外部 API 阻塞；
              状态停在「未向量化」，配好 Key 再重跑一次即可补齐。</li>
          </ul>
        </div>

        <div class="card">
          <h3>4. 两种协议的适配点</h3>
          <pre class="code"><code>{{ codeEmbed }}</code></pre>
          <p class="note">
            百炼原生吃 <code>input.contents</code> 的 <code>{text}</code> / <code>{image}</code>，
            OpenAI 兼容吃 <code>input</code> 的 <code>{type:text}</code> / <code>{type:image_url}</code>。
            判断顺序是「先看地址是不是 dashscope，再看协议字段」，这样用户在管理台把协议选错也能跑，
            少一次「配置看起来对但请求 400」的排查。
          </p>
        </div>

        <div class="card">
          <h3>5. 检索与鉴权</h3>
          <pre class="code"><code>{{ codeSearch }}</code></pre>
          <p class="note">
            <code>&lt;img&gt;</code> 发不了自定义请求头，所以文件接口同时接受 <code>?token=</code>；
            前端拼 <code>url</code> 时统一带上，避免「列表看得见、图片全裂」。
          </p>
        </div>

        <div class="card">
          <h3>6. 降级边界</h3>
          <el-table :data="mmEdges" size="small" border>
            <el-table-column prop="scene" label="场景" width="230" />
            <el-table-column prop="behavior" label="行为" />
          </el-table>
        </div>
      </el-tab-pane>

      <!-- ================= 约定 ================= -->
      <el-tab-pane label="注释与约定" name="convention">
        <div class="card">
          <h3>写代码时遵守的几条</h3>
          <ol class="rules">
            <li><strong>模块开头写「为什么存在」：</strong>例如 <code>graphrag/config.py</code> 的 docstring 说明
              「v2 默认关闭，关闭时 v1 路由、表、启动流程完全一致」，比逐个函数注释更有用。</li>
            <li><strong>常量集中在文件顶部并带单位：</strong><code>MAX_CONTEXT_CHARS = 9000</code>、
              <code>MIN_SECTION_SCORE = 0.40</code>，调参只改一处。</li>
            <li><strong>注释解释取舍与坑，不复述代码：</strong>「父块不向量化，算进覆盖率分母会永远停在 79%」
              这类结论比「遍历列表」有价值。</li>
            <li><strong>错误走业务码 + 中文提示：</strong><code>raise CustomException(ResultCode.PARAM_ERROR, "…")</code>，
              前端只展示 <code>msg</code>，测试断言也断言这句话。</li>
            <li><strong>service 返回 dict、api 保持薄：</strong>接口层只做参数校验和 <code>Result.success()</code>，
              业务分支全部留在 service，便于单测直接调函数。</li>
            <li><strong>平台坑写进注释：</strong>「Windows 上 psycopg 不能用 ProactorEventLoop」、
              「uvicorn StatReload 偶尔卡在 Reloading 需重启」——下一个人不用再踩一次。</li>
          </ol>
          <pre class="code"><code>{{ codeComment }}</code></pre>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const tab = ref('wiki')

// 表格只列「改代码时真正会打开」的文件，不做全量清单，避免过期
const wikiFiles = [
  { file: 'models/wiki.py', duty: '8 张表：空间、页面、小节、小节来源、页间链接、构建任务、问答运行、运行步骤', entry: 'WikiPage / WikiSection / WikiAskRun' },
  { file: 'ai/wiki_store.py', duty: 'Wiki 专用向量存取：建表、upsert、按空间检索、清理', entry: 'ensure_schema / vector_hits' },
  { file: 'service/wiki_service.py', duty: '读接口：空间、页面、小节、来源片段', entry: 'list_spaces / page_detail' },
  { file: 'service/wiki_qa_service.py', duty: '在线问答：检索、筛选、拼上下文、流式生成、写链路与成本', entry: 'answer_stream / locate_sections' },
  { file: 'api/wiki.py', duty: 'HTTP 层，SSE 用 StreamingResponse + sse-starlette', entry: '/wiki/ask、/wiki/runs' },
  { file: 'scripts/wiki_offline_build.py', duty: '文档 → 片段（沿用 v1 切分），写 document_chunk', entry: 'build_kb（--kb / --sweep）' },
  { file: 'scripts/wiki_section_embed.py', duty: '小节向量化，写 wiki_section_vector', entry: 'run（按 wiki_page 批量）' },
  { file: 'scripts/wiki_seed_import.py', duty: '按标题路径把片段归并成 page/section 并写来源', entry: 'import_kb（--kb）' },
  { file: 'scripts/wiki_llm_compose.py', duty: '两段式生成：先页元信息、再逐节正文；并发 5，失败重试', entry: 'compose（--space / --dry-run）' },
  { file: 'scripts/wiki_polish.py', duty: '合并同主题页、去重重复句、补摘要与标签', entry: 'polish（--space-id / --dry-run）' },
]

const mmFiles = [
  { file: 'graphrag/config.py', duty: '总开关与三个阶段开关，健康检查与前端共用同一份状态', entry: 'GRAPHRAG_ENABLED / GRAPHRAG_STAGES' },
  { file: 'graphrag/element_service.py', duty: '抽图、落盘、入库、批量向量化、检索（文字/图片）', entry: 'ingest / search_text / search_image' },
  { file: 'graphrag/store.py', duty: 'PG 向量表：建表校验维度、upsert、余弦检索、按文档清理', entry: 'ensure_schema / search' },
  { file: 'graphrag/api/__init__.py', duty: '6 个接口；取图接口额外接受 ?token=', entry: '/graph/element/*' },
  { file: 'ai/model_factory.py', duty: '多模态模型类型、双协议适配器、连通性测试', entry: 'MultimodalEmbedder / build_multimodal_embedder' },
  { file: 'models/graphrag.py', duty: 'element_image 元数据表（唯一键保证幂等）', entry: 'ElementImage' },
  { file: 'service/ai_model_config_service.py', duty: '模型类型与维度校验（多模态与嵌入同样必填维度）', entry: 'MODEL_TYPES / DIMENSION_TYPES' },
  { file: 'vue/src/views/graph/Element.vue', duty: '管理台页面：抽取、文字找图、以图搜图', entry: 'ingest / searchByText' },
  { file: 'scripts/v2_schema.py', duty: 'MySQL 建表（幂等），向量表由 PG 侧自动创建', entry: 'main' },
]

const mmEdges = [
  { scene: '未配置/未启用多模态模型', behavior: '抽图照常入库，vector_status=未向量化，搜索提示先配置模型' },
  { scene: '向量维度与表不一致', behavior: '入库前校验并报错，提示先 drop element_vector 再重跑' },
  { scene: '单张图向量化失败', behavior: '失败原因写 vector_error，其余图片继续，重跑只补失败项' },
  { scene: '图片小于 1KB', behavior: '直接跳过，不入库' },
  { scene: '总开关关闭', behavior: '/graph/* 全部 404，v1 行为与未加 v2 时完全一致' },
  { scene: '非 PDF 文档', behavior: '返回明确提示「P1 只支持 PDF」，不静默失败' },
  { scene: '以图搜图超过 10MB', behavior: '接口拒绝并提示压缩，避免一次请求打满内存' },
]

const codeWikiOffline = [
  '# scripts/wiki_llm_compose.py（节选）',
  '# 第一段：只决定「这页叫什么、摘要是什么、收哪些片段」，不写正文。',
  'meta_prompt = prompt_map["WIKI_PAGE_META"].format(',
  '    space_name=space.name, chunks=chunk_block,',
  ')',
  'pages = await _ask_json(meta_prompt)          # 解析失败只跳过这一组，不中断整批',
  '',
  '# 第二段：逐节写。每节只带自己那节的片段，避免模型把别的节内容串进来。',
  'for section in page["sections"]:',
  '    text = await _ask_text(prompt_map["WIKI_SECTION"].format(',
  '        page_title=page["title"], section_title=section["title"],',
  '        chunks=section_chunks, prev_tail=prev_tail,      # 带上一节结尾，段落衔接更顺',
  '    ))',
  '    prev_tail = text[-120:]',
].join('\n')

const codeWikiAnswer = [
  '# service/wiki_qa_service.py（节选，注释为原注释）',
  'async def answer_stream(user_id, question, space_id=None, history=None):',
  '    run = await WikiAskRun.create(...)            # 先落 run，失败也能按 run_no 查',
  '    sections = await locate_sections(question, space_id)   # 向量召回 + 阈值 + 配额',
  '    if not sections:',
  '        yield _event("delta", {"text": NO_HIT_ANSWER})     # 无命中不调模型，省一次钱',
  '        yield _event("done", {"run_id": run.id})',
  '        return',
  '    yield _event("citations", {"items": [...]})   # 引用先到，正文慢慢流',
  '    context = build_wiki_context(sections)        # 每节带来源与页码，供模型标注',
  '    meter = usage.start(model_name)               # 成本从第一个 token 开始算',
  '    async for delta in model.astream(prompt):',
  '        yield _event("delta", {"text": delta})',
  '    bill = usage.stop(meter)',
  '    await _write_step(..., bill=bill, tokens=bill.prompt_tokens)  # 生成步单独标价',
].join('\n')

const codeIngest = [
  '# graphrag/element_service.py（节选）',
  'async def ingest(document_id: int) -> dict:',
  '    document = await KnowledgeDocument.get_or_none(id=document_id)',
  '    if document.ext.lower() != "pdf":',
  '        return {"total": 0, "message": "P1 只解析 PDF，其他格式等 P2"}',
  '',
  '    for page_no, image_bytes in _extract_images(path):',
  '        if len(image_bytes) < MIN_IMAGE_BYTES:   # 1000 字节：图标与线条算不上“图”',
  '            continue',
  '        storage_path = _save(document_id, page_no, index, image_bytes)',
  '        element, _ = await ElementImage.get_or_create(',
  '            document_id=document_id, page_no=page_no, element_index=index,',
  '            defaults={"storage_path": storage_path, ...},   # 唯一键兜住重复抽取',
  '        )',
  '',
  '    embedder = await build_multimodal_embedder()   # 没配模型返回 None，不抛错',
  '    if embedder is None:',
  '        return {"total": n, "vectorized": 0, "message": "未配置多模态嵌入模型"}',
].join('\n')

const codeEmbed = [
  '# ai/model_factory.py（节选）',
  'def _openai_item(self, payload: dict) -> dict:',
  '    if "text" in payload:',
  '        return {"type": "text", "text": payload["text"]}',
  '    return {"type": "image_url", "image_url": {"url": payload["image"]}}',
  '',
  'async def _call_native(self, images):',
  '    body = {',
  '        "model": self.config.model_name,',
  '        "input": {"contents": [{"image": _data_url(b, "image/png")} for b in images]},',
  '        "parameters": {"dimension": self.config.dimension},   # 维度必须与 PG 表一致',
  '    }',
  '    resp = await self._client.post(self._native_url(), json=body, headers=...)',
  '    return [item["embedding"] for item in resp.json()["output"]["embeddings"]]',
].join('\n')

const codeSearch = [
  '# graphrag/store.py（节选）：pgvector 的 <=> 是余弦距离，分数换成 1 - 距离',
  'async def search(embedding, limit=10, document_id=None):',
  '    sql = """',
  '        select element_id, document_id, page_no,',
  '               1 - (embedding <=> %s::vector) as score',
  '        from element_vector',
  '        where (%s is null or document_id = %s)',
  '        order by embedding <=> %s::vector',
  '        limit %s',
  '    """',
  '',
  '# graphrag/api/__init__.py（节选）：<img> 带不了请求头，用 query 兜底',
  '@router.get("/element/file/{element_id}")',
  'async def element_file(element_id: int, request: Request, token: str = ""):',
  '    await require_admin(request.headers.get("token") or token)',
].join('\n')

const codeComment = [
  '# 反例：复述代码，不提供信息',
  '# 遍历 sections',
  'for section in sections:',
  '',
  '# 正例：说清楚为什么这样写、不这样写会怎样',
  '# 父块按设计不向量化：把它算进覆盖率分母，覆盖率会永远停在 79% 左右。',
  '# 分母只统计 vector_status="已完成" 的片段。',
  'total = await DocumentChunk.filter(kb_id=kb_id, vector_status="已完成").count()',
].join('\n')
</script>

<style scoped>
.impl-page { padding: 4px 2px 30px; }
.impl-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.impl-head h2 { margin: 0 0 8px; font-size: 20px; color: #303133; }
.lead { margin: 0; color: #606266; line-height: 1.75; max-width: 980px; font-size: 13.5px; }
.impl-tabs { margin-top: 12px; }
.card { background: #fff; border-radius: 6px; padding: 16px 18px; margin-bottom: 12px; box-shadow: 0 1px 4px rgba(0, 21, 41, .06); }
.card h3 { margin: 0 0 12px; font-size: 15px; color: #303133; }
.flow { display: flex; flex-direction: column; gap: 8px; margin-bottom: 10px; }
.flow-row { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 12.5px; }
.flow-label { width: 46px; color: #909399; flex: none; }
.flow-row code { background: #f4f6f9; border: 1px solid #e6e9ef; border-radius: 4px; padding: 2px 7px; color: #2f4f6f; }
.flow-row i { color: #b7bec9; font-style: normal; }
.note { margin: 6px 0 0; color: #666; line-height: 1.8; font-size: 13px; }
.note code, .why code, .rules code { background: #f5f7fa; border-radius: 3px; padding: 1px 5px; color: #476582; font-size: 12.5px; }
.code { margin: 10px 0 4px; background: #1f2430; color: #d6deeb; border-radius: 6px; padding: 14px 16px; overflow-x: auto; font-size: 12.5px; line-height: 1.75; }
.code code { font-family: Consolas, "Courier New", monospace; white-space: pre; }
.why { margin: 8px 0 0; padding-left: 18px; color: #606266; font-size: 13px; line-height: 1.9; }
.rules { margin: 0 0 4px; padding-left: 20px; color: #606266; font-size: 13px; line-height: 1.95; }
.file-table { margin-top: 2px; font-size: 12.5px; }
</style>
