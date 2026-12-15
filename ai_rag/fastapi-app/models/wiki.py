"""Wiki 知识库模型。

和现有的“知识库 / 文档 / 片段”是并行的另一套结构，不改动原表：

    wiki_space          一个知识库编译出来的 wiki 空间
    wiki_page           一页 = 一个主题，正文由若干小节拼成
    wiki_section        小节，每个小节挂着来源片段，可以反查原文
    wiki_section_source 小节 ↔ 片段 的溯源关系
    wiki_page_link      页面之间的互链
    wiki_build_task     编译任务（统计与扩展用，本期只建表不写）

正文以 Markdown 存在 content_md 里，前端统一用 MarkdownText 渲染。
"""

from tortoise import fields
from tortoise.models import Model


class WikiSpace(Model):
    """Wiki 空间表。一个知识库对应一个空间，删除知识库时空间不跟着删。"""

    id = fields.IntField(primary_key=True)
    # 来源知识库，页面内容全部来自这个库里的片段
    kb_id = fields.IntField()
    name = fields.CharField(max_length=255)
    description = fields.CharField(max_length=1000, null=True)
    # 编译方式：离线骨架（聚类+关键词）或 LLM 成稿，本期只用到骨架
    build_mode = fields.CharField(max_length=20, default="离线骨架")
    status = fields.CharField(max_length=20, default="待编译")
    # 生成小节向量时用的模型配置，和知识库一样建好后锁定
    model_config_id = fields.IntField(null=True)
    # 冗余统计列，页面列表和空间卡片直接读，不现算
    page_count = fields.IntField(default=0)
    section_count = fields.IntField(default=0)
    chunk_total = fields.IntField(default=0)
    chunk_covered = fields.IntField(default=0)
    last_build_time = fields.DatetimeField(null=True)
    create_user_id = fields.IntField(null=True)
    create_time = fields.DatetimeField(auto_now_add=True)
    update_time = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "wiki_space"


class WikiPage(Model):
    """Wiki 页面表。一页讲一个主题，slug 在同一空间内唯一。"""

    id = fields.IntField(primary_key=True)
    space_id = fields.IntField()
    kb_id = fields.IntField()
    title = fields.CharField(max_length=255)
    # URL 片段，英文或拼音，同一空间内不重复
    slug = fields.CharField(max_length=255)
    # overview=主题页 detail=实体细节步骤页 faq=问答页
    page_type = fields.CharField(max_length=20, default="overview")
    summary = fields.CharField(max_length=1000, null=True)
    content_md = fields.TextField(null=True)
    # 关键词逗号拼接，用于搜索和页面互链推荐
    keywords = fields.CharField(max_length=500, null=True)
    section_count = fields.IntField(default=0)
    char_count = fields.IntField(default=0)
    source_doc_count = fields.IntField(default=0)
    # 覆盖率打分，低分的页面会在管理台标成“待完善”
    quality_score = fields.DecimalField(max_digits=4, decimal_places=3, null=True)
    status = fields.CharField(max_length=20, default="已生成")
    # 页面每次重编译版本加一，便于前端缓存失效
    version = fields.IntField(default=1)
    # 成稿（写入）时的成本：build_source 区分实测与按正文估算
    build_prompt_tokens = fields.IntField(default=0)
    build_completion_tokens = fields.IntField(default=0)
    build_cost = fields.DecimalField(max_digits=12, decimal_places=6, default=0)
    build_model = fields.CharField(max_length=64, null=True)
    build_source = fields.CharField(max_length=16, null=True)
    sort_no = fields.IntField(default=0)
    create_time = fields.DatetimeField(auto_now_add=True)
    update_time = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "wiki_page"
        unique_together = (("space_id", "slug"),)


class WikiSection(Model):
    """小节表。页面正文拆成小节，检索和引用都落到小节粒度。"""

    id = fields.IntField(primary_key=True)
    page_id = fields.IntField()
    space_id = fields.IntField()
    heading = fields.CharField(max_length=255)
    # 1=页面内一级标题，2=二级标题，对应 Markdown 的 # 和 ##
    level = fields.SmallIntField(default=2)
    content_md = fields.TextField(null=True)
    char_count = fields.IntField(default=0)
    sort_no = fields.IntField(default=0)
    # 来源片段 ID 的 JSON 数组，如 [232, 233]
    source_chunk_ids = fields.CharField(max_length=500, null=True)
    embedding_status = fields.CharField(max_length=20, default="待向量化")
    create_time = fields.DatetimeField(auto_now_add=True)
    update_time = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "wiki_section"


class WikiSectionSource(Model):
    """小节来源表。一条记录 = 某小节引用了某个片段，正文里点击角标按它回溯。"""

    id = fields.BigIntField(primary_key=True)
    section_id = fields.IntField()
    page_id = fields.IntField()
    chunk_id = fields.IntField()
    document_id = fields.IntField(null=True)
    kb_id = fields.IntField(null=True)
    similarity = fields.FloatField(null=True)
    create_time = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "wiki_section_source"
        unique_together = (("section_id", "chunk_id"),)


class WikiPageLink(Model):
    """页面互链表。从正文里的 [[页面名]] 解析出来，用于“相关页面”。"""

    id = fields.BigIntField(primary_key=True)
    space_id = fields.IntField()
    from_page_id = fields.IntField()
    to_page_id = fields.IntField()
    link_text = fields.CharField(max_length=255, null=True)
    create_time = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "wiki_page_link"


class WikiBuildTask(Model):
    """编译任务表。本期只建表：手动重建和定时重建都要落一条任务记录。"""

    id = fields.IntField(primary_key=True)
    space_id = fields.IntField()
    task_type = fields.CharField(max_length=20, default="全量重建")
    status = fields.CharField(max_length=20, default="等待中")
    total_pages = fields.IntField(default=0)
    done_pages = fields.IntField(default=0)
    total_sections = fields.IntField(default=0)
    total_chunks = fields.IntField(default=0)
    cost_millis = fields.IntField(default=0)
    error_message = fields.CharField(max_length=1000, null=True)
    create_time = fields.DatetimeField(auto_now_add=True)
    update_time = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "wiki_build_task"


class WikiAskRun(Model):
    """Wiki 问答运行记录表。

    一次提问就是一条运行记录：问了什么、在哪个范围问、召回了多少片段/小节、
    最终引用了哪几节、回答了多久、有没有走无命中或报错，全部落在这里。
    时间线要看每一步的输入输出，明细在 wiki_ask_step。
    """

    id = fields.IntField(primary_key=True)
    # 运行编号，列表和日志里用它做人类可读的标识
    run_no = fields.CharField(max_length=64, unique=True)
    user_id = fields.IntField(null=True)
    space_id = fields.IntField(null=True)
    # 冗余空间名：空间改名后历史记录仍然还原当时的范围
    space_name = fields.CharField(max_length=255, null=True)
    question = fields.CharField(max_length=1000)
    # 已完成 / 无命中 / 失败 / 已停止
    status = fields.CharField(max_length=20, default="运行中")
    sections_count = fields.IntField(default=0)
    chunks = fields.IntField(default=0)
    # 拼给模型的资料段字符数，直观看出上下文预算用得满不满
    context_chars = fields.IntField(default=0)
    # 首字延迟：检索 + prompt 渲染 + 模型首个 token
    first_token_millis = fields.BigIntField(null=True)
    answer = fields.TextField(null=True)
    # 引用快照 JSON，页面详情直接回放，不用再查 wiki 表
    citations = fields.TextField(null=True)
    # 成本：本次问答的 token 与费用 + 引用页面在成稿时的构建成本（知识库价格）
    prompt_tokens = fields.IntField(default=0)
    completion_tokens = fields.IntField(default=0)
    cached_tokens = fields.IntField(default=0)
    cost = fields.DecimalField(max_digits=12, decimal_places=6, default=0)
    kb_cost = fields.DecimalField(max_digits=12, decimal_places=6, default=0)
    model_name = fields.CharField(max_length=64, null=True)
    error_message = fields.CharField(max_length=500, null=True)
    cost_millis = fields.BigIntField(null=True)
    create_time = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "wiki_ask_run"


class WikiAskStep(Model):
    """Wiki 问答步骤表。

    和 AgentStep 同一套思路：node_name 是链路节点（retrieve/select/context/
    prompt/generate/done），step_name 是给人看的中文名，request/response 存
    JSON 字符串，前端按 step_index 画时间线。
    """

    id = fields.BigIntField(primary_key=True)
    run_id = fields.IntField()
    step_index = fields.IntField(default=0)
    step_name = fields.CharField(max_length=100, null=True)
    node_name = fields.CharField(max_length=50, null=True)
    request_params = fields.TextField(null=True)
    response_result = fields.TextField(null=True)
    step_status = fields.CharField(max_length=20, default="成功")
    # 本步的 token 与费用（generate 步骤会把这次生成的用量记在这里）
    prompt_tokens = fields.IntField(default=0)
    completion_tokens = fields.IntField(default=0)
    cached_tokens = fields.IntField(default=0)
    cost = fields.DecimalField(max_digits=12, decimal_places=6, default=0)
    model_name = fields.CharField(max_length=64, null=True)
    error_message = fields.CharField(max_length=500, null=True)
    cost_millis = fields.BigIntField(null=True)
    create_time = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "wiki_ask_step"
