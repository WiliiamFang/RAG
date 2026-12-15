"""Wiki 读接口的业务逻辑。

本期只做“看”：空间列表、页面列表、页面详情（含小节与出处）。
重建、编辑、LLM 成稿放到后续版本，这里先不用写权限校验之外的守卫。
"""

import json
from typing import List

from tortoise.expressions import Q

from common.exception_handler import CustomException
from models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
from models.wiki import WikiPage, WikiSection, WikiSectionSource, WikiSpace


def space_dict(space: WikiSpace, kb_name: str = "") -> dict:
    # 空间卡片要显示“来自哪个知识库”，kb 名单独查出来拼上，不做联表
    coverage = 0.0
    if space.chunk_total:
        coverage = round(space.chunk_covered / space.chunk_total, 3)
    return {
        "id": space.id,
        "kb_id": space.kb_id,
        "kb_name": kb_name,
        "name": space.name,
        "description": space.description,
        "build_mode": space.build_mode,
        "status": space.status,
        "page_count": space.page_count,
        "section_count": space.section_count,
        "chunk_total": space.chunk_total,
        "chunk_covered": space.chunk_covered,
        # 覆盖率 = 已引用片段 / 库内片段总数，直接给前端画进度条
        "coverage": coverage,
        "last_build_time": space.last_build_time,
    }


def page_dict(page: WikiPage) -> dict:
    # 列表页只需要这几个字段，正文不返回，避免列表接口拖大
    return {
        "id": page.id,
        "space_id": page.space_id,
        "title": page.title,
        "slug": page.slug,
        "page_type": page.page_type,
        "summary": page.summary,
        "keywords": page.keywords,
        "section_count": page.section_count,
        "char_count": page.char_count,
        "source_doc_count": page.source_doc_count,
        "quality_score": float(page.quality_score) if page.quality_score is not None else None,
        "status": page.status,
        "sort_no": page.sort_no,
    }


def section_dict(section: WikiSection, sources: List[dict]) -> dict:
    return {
        "id": section.id,
        "page_id": section.page_id,
        "heading": section.heading,
        "level": section.level,
        "content_md": section.content_md,
        "char_count": section.char_count,
        "sort_no": section.sort_no,
        "source_chunk_ids": _parse_chunk_ids(section.source_chunk_ids),
        # 出处直接嵌在小节里，前端点角标就能展开，不用再发一次请求
        "sources": sources,
    }


def _parse_chunk_ids(raw: str | None) -> List[int]:
    # source_chunk_ids 存的是 JSON 数组字符串，历史数据可能是 null
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    return [int(item) for item in value if str(item).isdigit()]


async def list_spaces() -> List[dict]:
    spaces = await WikiSpace.all().order_by("id")
    # 一次把用到的知识库名查出来，避免在循环里逐条查
    kb_ids = {space.kb_id for space in spaces}
    kb_names = {}
    if kb_ids:
        rows = await KnowledgeBase.filter(id__in=list(kb_ids)).values("id", "name")
        kb_names = {row["id"]: row["name"] for row in rows}
    return [space_dict(space, kb_names.get(space.kb_id, "")) for space in spaces]


async def list_pages(space_id: int, keyword: str = "") -> List[dict]:
    if not await WikiSpace.exists(id=space_id):
        raise CustomException("未找到Wiki空间")
    query = WikiPage.filter(space_id=space_id)
    if keyword:
        # 标题和关键词都参与搜索，管理台左侧搜索框就按这个来
        query = query.filter(
            Q(title__contains=keyword) | Q(keywords__contains=keyword)
        )
    pages = await query.order_by("sort_no", "id")
    return [page_dict(page) for page in pages]


async def get_page(page_id: int) -> dict:
    page = await WikiPage.get_or_none(id=page_id)
    if page is None:
        raise CustomException("未找到Wiki页面")
    space = await WikiSpace.get_or_none(id=page.space_id)

    sections = await WikiSection.filter(page_id=page_id).order_by("sort_no", "id")
    # 一个页面的所有来源一次查完，再按 section 分组，避免 N+1
    source_rows = await WikiSectionSource.filter(page_id=page_id)
    chunk_ids = [row.chunk_id for row in source_rows]
    chunk_map, doc_map = {}, {}
    if chunk_ids:
        chunks = await KnowledgeChunk.filter(id__in=chunk_ids).values(
            "id", "content", "title_path", "document_id", "kb_id"
        )
        chunk_map = {row["id"]: row for row in chunks}
        doc_ids = {row["document_id"] for row in chunks if row["document_id"]}
        if doc_ids:
            docs = await KnowledgeDocument.filter(id__in=list(doc_ids)).values("id", "name")
            doc_map = {row["id"]: row["name"] for row in docs}

    grouped: dict[int, List[dict]] = {}
    for row in source_rows:
        chunk = chunk_map.get(row.chunk_id) or {}
        excerpt = (chunk.get("content") or "").strip().replace("\n", " ")
        grouped.setdefault(row.section_id, []).append({
            "chunk_id": row.chunk_id,
            "document_id": row.document_id,
            "document_name": doc_map.get(row.document_id, ""),
            "title_path": chunk.get("title_path"),
            # 原文太长，只回前 120 字，点“查看原文”再单独取
            "excerpt": excerpt[:120],
            "similarity": row.similarity,
        })

    section_list = [section_dict(section, grouped.get(section.id, [])) for section in sections]
    prev_page, next_page = await _neighbors(page)
    return {
        "page": page_dict(page),
        "space": space_dict(space, "") if space else None,
        "sections": section_list,
        "prev": prev_page,
        "next": next_page,
    }


async def _neighbors(page: WikiPage) -> tuple[dict | None, dict | None]:
    # 按 sort_no 取上下页，用于详情页底部的翻页
    prev_row = await WikiPage.filter(
        space_id=page.space_id, sort_no__lt=page.sort_no
    ).order_by("-sort_no").first()
    next_row = await WikiPage.filter(
        space_id=page.space_id, sort_no__gt=page.sort_no
    ).order_by("sort_no").first()
    to_brief = lambda row: {"id": row.id, "title": row.title} if row else None
    return to_brief(prev_row), to_brief(next_row)


async def list_sources(section_id: int) -> List[dict]:
    # 管理台点“出处”时单独取全量原文，列表接口里只给摘要
    rows = await WikiSectionSource.filter(section_id=section_id)
    if not rows:
        return []
    chunk_ids = [row.chunk_id for row in rows]
    chunks = await KnowledgeChunk.filter(id__in=chunk_ids).values(
        "id", "content", "title_path", "document_id", "chunk_index"
    )
    chunk_map = {row["id"]: row for row in chunks}
    doc_ids = {row["document_id"] for row in chunks if row["document_id"]}
    docs = await KnowledgeDocument.filter(id__in=list(doc_ids)).values("id", "name")
    doc_map = {row["id"]: row["name"] for row in docs}
    result = []
    for row in rows:
        chunk = chunk_map.get(row.chunk_id) or {}
        result.append({
            "chunk_id": row.chunk_id,
            "document_id": row.document_id,
            "document_name": doc_map.get(row.document_id, ""),
            "title_path": chunk.get("title_path"),
            "chunk_index": chunk.get("chunk_index"),
            "content": chunk.get("content") or "",
            "similarity": row.similarity,
        })
    return result
