"""Wiki 问答：只用 wiki 小节回答，答案带小节引用。

链路和聊天问答不同：证据单位是 **wiki 小节**，而不是片段。
定位方式有两条，按可靠性排序：

1. 小节向量：直接拿问题去 wiki_section_vector 里找主题稿，命中即整节；
2. 片段向量兜底：老数据还没建小节向量时，先查片段，再映射到引用它的片段。

两条路的结果合并后按页面去重，避免一个满是小节的页面把引用名额占满。
"""

import json
from typing import AsyncGenerator, List

from ai import model_factory, prompt_loader, wiki_store
from common.exception_handler import CustomException
from common.times import cost_millis, now
from models.wiki import WikiPage, WikiSection, WikiSectionSource, WikiSpace
from service import retrieval_service

# 单个小节的正文上限：小节通常 200-1500 字，超长的截断，避免一个页面吃掉整个上下文
SECTION_CHAR_LIMIT = 2000
# 全部小节加起来的上限。6 节 × 2000 字还不够用，就给到 9000，
# 模型能同时看到多个页面的依据，回答才不至于只剩一段摘要
MAX_CONTEXT_CHARS = 9000
# 一次最多引用几个小节
MAX_SECTIONS = 6
# 同一页面最多引用几节：跨页综合比堆在一页更像“知识库回答”
MAX_SECTIONS_PER_PAGE = 3
# 小节最低得分：低于它说明只是词面擦边（实测相关问题 0.6+，无关问题 0.30-0.35），
# 直接按“没覆盖”处理，既不引错来源，也省一次模型调用
MIN_SECTION_SCORE = 0.40
# 多轮对话带给模型的上文轮数与单条上限
MAX_HISTORY_TURNS = 3
HISTORY_CHAR_LIMIT = 600
NO_HIT_ANSWER = "Wiki 里还没有覆盖这个问题的内容。可以换个问法，或先到「知识库管理」补充相关文档后重建 Wiki。"


def _event(name: str, payload: dict) -> dict:
    return {"event": name, "data": json.dumps(payload, ensure_ascii=False)}


def _score_of(item: dict) -> float:
    # 检索结果的分数字段在不同策略下可能是 score 或 similarity，取到哪个用哪个
    value = item.get("score")
    if value is None:
        value = item.get("similarity")
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def trim_section(content: str | None) -> str:
    """小节正文按上限截断，尽量切在句号处，避免半句话。"""
    text = (content or "").strip()
    if len(text) <= SECTION_CHAR_LIMIT:
        return text
    cut = text[:SECTION_CHAR_LIMIT]
    for mark in ("。", "\n", "；"):
        index = cut.rfind(mark)
        if index > SECTION_CHAR_LIMIT * 0.6:
            return cut[: index + 1]
    return cut


def _excerpt(content: str | None, limit: int = 280) -> str:
    """给来源抽屉用的纯文本预览：去掉 Markdown 记号，压成一行，不泄露太多正文。"""
    import re

    text = (content or "").strip()
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"[*_`>|]", "", text)
    text = re.sub(r"^\s*[-+]\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*\d+[.)]\s+", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for mark in ("。", "；", "，", " "):
        index = cut.rfind(mark)
        if index > limit * 0.5:
            return cut[: index + 1] + "…"
    return cut + "…"


def build_wiki_context(sections: List[dict]) -> str:
    """把小节拼成资料段。编号和 citations 的 no 一一对应，模型按编号引用。"""
    parts = []
    used = 0
    for item in sections:
        body = trim_section(item.get("content_md"))
        block = f"【{item['no']}】《{item['page_title']}》 · {item['heading']}\n{body}"
        if used + len(block) > MAX_CONTEXT_CHARS:
            break
        parts.append(block)
        used += len(block)
    return "\n\n".join(parts)


def format_history(history: List[dict] | None) -> str:
    """把前几轮对话压成一段文本。只保留最近 3 轮，单条截断，防止上下文失控。"""
    if not history:
        return "（无，这是本轮对话的第一个问题）"
    lines = []
    for item in history[-MAX_HISTORY_TURNS * 2:]:
        role = "用户" if item.get("role") == "user" else "助手"
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        lines.append(f"{role}：{content[:HISTORY_CHAR_LIMIT]}")
    return "\n".join(lines) if lines else "（无，这是本轮对话的第一个问题）"


async def _resolve_spaces(space_id: int | None) -> List[WikiSpace]:
    query = WikiSpace.all()
    if space_id:
        query = query.filter(id=space_id)
    spaces = await query.order_by("id")
    if space_id and not spaces:
        raise CustomException("未找到Wiki空间")
    return spaces


async def _vector_hits(question: str, spaces: List[WikiSpace], limit: int) -> List[dict]:
    """小节向量召回。库里没有建向量时返回空，让片段兜底接管，不影响可用性。"""
    try:
        config = await model_factory.load_enabled(model_factory.EMBEDDING)
        embeddings = model_factory.build_embeddings(config)
        vector = await embeddings.aembed_query(question)
        return await wiki_store.search_sections(
            [space.id for space in spaces], vector, top_k=limit * 5
        )
    except Exception:  # noqa: BLE001 向量表缺失/模型不可用时降级，不把问答整体拖垮
        return []


async def locate_sections(
    question: str, space_id: int | None = None, limit: int = MAX_SECTIONS
) -> dict:
    """问题 → 小节（小节向量优先，片段映射兜底）。

    返回的 sections 只保留得分最高、且正文非空的小节；
    没有任何命中时返回空列表，由调用方决定兜底话术。
    """
    if not question or not question.strip():
        raise CustomException("请输入问题")
    spaces = await _resolve_spaces(space_id)
    if not spaces:
        raise CustomException("Wiki 还没有任何空间，请先到「Wiki 知识库」生成页面")
    kb_ids = sorted({space.kb_id for space in spaces})
    space_names = {space.kb_id: space.name for space in spaces}

    best: dict[int, float] = {}
    for hit in await _vector_hits(question.strip(), spaces, limit):
        score = float(hit.get("score") or 0.0)
        if score >= MIN_SECTION_SCORE and score > best.get(hit["section_id"], -1):
            best[hit["section_id"]] = score

    # 片段兜底：Wiki 刚生成、小节向量还没重建时仍然能答
    strategy = await retrieval_service.load_strategy(None)
    outcome = await retrieval_service.retrieve(kb_ids, question.strip(), strategy)
    results = outcome.get("results") or []
    if results:
        chunk_ids = [item.get("chunk_id") for item in results if item.get("chunk_id")]
        score_by_chunk = {item.get("chunk_id"): _score_of(item) for item in results}
        rows = await WikiSectionSource.filter(chunk_id__in=chunk_ids)
        for row in rows:
            score = score_by_chunk.get(row.chunk_id, 0.0)
            if score >= MIN_SECTION_SCORE and score > best.get(row.section_id, -1):
                best[row.section_id] = score

    if not best:
        return {
            "sections": [],
            "chunks": len(results),
            "queries": outcome.get("queries", []),
            "stats": await _scope_stats(spaces),
        }

    ranked = sorted(best.items(), key=lambda pair: pair[1], reverse=True)
    section_ids = [section_id for section_id, _ in ranked]
    sections = await WikiSection.filter(id__in=section_ids)
    section_map = {section.id: section for section in sections}
    pages = await WikiPage.filter(id__in={s.page_id for s in sections}).values(
        "id", "title", "space_id", "kb_id", "source_doc_count"
    )
    page_map = {row["id"]: row for row in pages}

    picked = []
    per_page: dict[int, int] = {}
    for section_id, score in ranked:
        section = section_map.get(section_id)
        if section is None or not (section.content_md or "").strip():
            continue
        if per_page.get(section.page_id, 0) >= MAX_SECTIONS_PER_PAGE:
            continue
        page = page_map.get(section.page_id) or {}
        picked.append({
            "no": len(picked) + 1,
            "space_id": section.space_id,
            "space_name": space_names.get(page.get("kb_id"), ""),
            "page_id": section.page_id,
            "page_title": page.get("title", ""),
            "section_id": section.id,
            "heading": section.heading,
            "char_count": section.char_count,
            "source_doc_count": page.get("source_doc_count", 0),
            "score": round(score, 3),
            # 正文不整段发给前端（太长），只给一段预览，供来源抽屉里快速判断
            "excerpt": _excerpt(section.content_md),
            # 完整正文只用来拼 context；前端要看全文就跳 wiki 页面
            "content_md": section.content_md,
        })
        per_page[section.page_id] = per_page.get(section.page_id, 0) + 1
        if len(picked) >= limit:
            break

    return {
        "sections": [{k: v for k, v in item.items() if k != "content_md"} for item in picked],
        "chunks": len(results),
        "queries": outcome.get("queries", []),
        "stats": await _scope_stats(spaces),
        "_context_sections": picked,
    }


async def _scope_stats(spaces: List[WikiSpace]) -> dict:
    """给前端显示的规模：几个页面、几个小节。让人知道答案背后有多少内容。"""
    return {
        "spaces": len(spaces),
        "pages": sum(space.page_count or 0 for space in spaces),
        "sections": sum(space.section_count or 0 for space in spaces),
    }


async def answer_stream(
    question: str, space_id: int | None = None, history: List[dict] | None = None
) -> AsyncGenerator[dict, None]:
    """SSE：citations 先发（页面先渲染引用），再逐字发答案，最后 done。"""
    started = now()
    try:
        found = await locate_sections(question, space_id)
        sections = found["sections"]
        if not sections:
            text = NO_HIT_ANSWER
            yield _event("delta", {"text": text})
            yield _event(
                "done",
                {
                    "sections": 0,
                    "chunks": found["chunks"],
                    "cost_millis": cost_millis(started),
                    "stats": found.get("stats", {}),
                },
            )
            return

        yield _event(
            "citations",
            {"sections": sections, "chunks": found["chunks"], "stats": found.get("stats", {})},
        )
        context = build_wiki_context(found["_context_sections"])
        prompt = await prompt_loader.render(
            "WIKI_ANSWER",
            context=context,
            question=question.strip(),
            history=format_history(history),
        )
        config = await model_factory.load_enabled(model_factory.CHAT)
        model = model_factory.build_chat_model(config)
        async for chunk in model.astream(prompt):
            text = str(chunk.content or "")
            if text:
                yield _event("delta", {"text": text})
        yield _event(
            "done",
            {
                "sections": len(sections),
                "chunks": found["chunks"],
                "cost_millis": cost_millis(started),
                "stats": found.get("stats", {}),
            },
        )
    except CustomException as exc:
        yield _event("error", {"message": exc.message})
    except Exception as exc:  # noqa: BLE001 面向使用者的兜底，细节留在后端日志
        yield _event("error", {"message": f"回答失败：{exc}"})
