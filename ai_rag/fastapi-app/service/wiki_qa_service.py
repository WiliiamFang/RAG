"""Wiki 问答：只用 wiki 小节回答，答案带小节引用。

链路和聊天问答不同：先检索片段，但**证据单位换成 wiki 小节**——
片段只用来定位“问题落在哪些小节”，真正喂给模型的是小节正文。

这样做的原因：
1. 小节是编译期写好的主题稿，比零散片段更完整，适合直接回答；
2. 引用能落到“《页面》· 小节”，点开就能回到 wiki 页面，而不是只给一段原文；
3. 覆盖率 100% 的前提下，每个小节都能回溯到片段，答案可核对。
"""

import json
from typing import AsyncGenerator, List

from ai import model_factory, prompt_loader
from common.exception_handler import CustomException
from common.times import cost_millis, now
from models.wiki import WikiPage, WikiSection, WikiSectionSource, WikiSpace
from service import retrieval_service

# 单个小节的正文上限：小节通常 200-1500 字，超长的截断，避免一个页面吃掉整个上下文
SECTION_CHAR_LIMIT = 1200
# 全部小节加起来的上限，和 graph.MAX_CONTEXT_CHARS 保持同一量级
MAX_CONTEXT_CHARS = 6000
# 一次最多引用几个小节，多了模型反而抓不住重点
MAX_SECTIONS = 4
# 小节最低得分：低于它说明只是词面擦边（实测相关问题 0.6+，无关问题 0.30-0.35），
# 直接按“没覆盖”处理，既不引错来源，也省一次模型调用
MIN_SECTION_SCORE = 0.45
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


async def _resolve_spaces(space_id: int | None) -> List[WikiSpace]:
    query = WikiSpace.all()
    if space_id:
        query = query.filter(id=space_id)
    spaces = await query.order_by("id")
    if space_id and not spaces:
        raise CustomException("未找到Wiki空间")
    return spaces


async def locate_sections(
    question: str, space_id: int | None = None, limit: int = MAX_SECTIONS
) -> dict:
    """问题 → 命中片段 → 这些片段所属的小节。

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

    # 用默认检索策略：Wiki 问答不暴露策略选择，保持行为稳定
    strategy = await retrieval_service.load_strategy(None)
    outcome = await retrieval_service.retrieve(kb_ids, question.strip(), strategy)
    results = outcome.get("results") or []
    if not results:
        return {"sections": [], "chunks": 0, "queries": outcome.get("queries", [])}

    # 片段 → 小节：一个片段可能被多个小节引用，取分数最高的那次
    chunk_ids = [item.get("chunk_id") for item in results if item.get("chunk_id")]
    score_by_chunk = {item.get("chunk_id"): _score_of(item) for item in results}
    rows = await WikiSectionSource.filter(chunk_id__in=chunk_ids)
    best: dict[int, float] = {}
    for row in rows:
        score = score_by_chunk.get(row.chunk_id, 0.0)
        if score > best.get(row.section_id, -1):
            best[row.section_id] = score
    if not best:
        return {"sections": [], "chunks": len(results), "queries": outcome.get("queries", [])}

    ranked = sorted(best.items(), key=lambda pair: pair[1], reverse=True)
    # 低分命中不参与引用：语料里总会被向量检索擦到边，但那些小节答不了问题
    ranked = [pair for pair in ranked if pair[1] >= MIN_SECTION_SCORE][: limit * 2]
    if not ranked:
        return {"sections": [], "chunks": len(results), "queries": outcome.get("queries", [])}
    section_ids = [section_id for section_id, _ in ranked]
    sections = await WikiSection.filter(id__in=section_ids)
    section_map = {section.id: section for section in sections}

    pages = await WikiPage.filter(id__in={s.page_id for s in sections}).values(
        "id", "title", "space_id", "kb_id", "source_doc_count"
    )
    page_map = {row["id"]: row for row in pages}

    picked = []
    for section_id, score in ranked:
        section = section_map.get(section_id)
        if section is None or not (section.content_md or "").strip():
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
            # 正文不发给前端（太长），只用它拼 context；前端要看原文就跳 wiki 页面
            "content_md": section.content_md,
        })
        if len(picked) >= limit:
            break

    return {
        "sections": [{k: v for k, v in item.items() if k != "content_md"} for item in picked],
        "chunks": len(results),
        "queries": outcome.get("queries", []),
        "_context_sections": picked,
    }


async def answer_stream(question: str, space_id: int | None = None) -> AsyncGenerator[dict, None]:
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
                {"sections": 0, "chunks": found["chunks"], "cost_millis": cost_millis(started)},
            )
            return

        yield _event("citations", {"sections": sections, "chunks": found["chunks"]})
        context = build_wiki_context(found["_context_sections"])
        prompt = await prompt_loader.render(
            "WIKI_ANSWER", context=context, question=question.strip()
        )
        config = await model_factory.load_enabled(model_factory.CHAT)
        model = model_factory.build_chat_model(config)
        async for chunk in model.astream(prompt):
            text = str(chunk.content or "")
            if text:
                yield _event("delta", {"text": text})
        yield _event(
            "done",
            {"sections": len(sections), "chunks": found["chunks"], "cost_millis": cost_millis(started)},
        )
    except CustomException as exc:
        yield _event("error", {"message": exc.message})
    except Exception as exc:  # noqa: BLE001 面向使用者的兜底，细节留在后端日志
        yield _event("error", {"message": f"回答失败：{exc}"})
