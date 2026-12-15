"""Wiki 问答：只用 wiki 小节回答，答案带小节引用。

链路和聊天问答不同：证据单位是 **wiki 小节**，而不是片段。
定位方式有两条，按可靠性排序：

1. 小节向量：直接拿问题去 wiki_section_vector 里找主题稿，命中即整节；
2. 片段向量兜底：老数据还没建小节向量时，先查片段，再映射到引用它的片段。

两条路的结果合并后按页面去重，避免一个满是小节的页面把引用名额占满。
"""

import json
import uuid
from decimal import Decimal
from typing import AsyncGenerator, List

from ai import model_factory, prompt_loader, usage, wiki_store
from common.exception_handler import CustomException
from common.times import cost_millis, now
from models.wiki import (
    WikiAskRun,
    WikiAskStep,
    WikiPage,
    WikiSection,
    WikiSectionSource,
    WikiSpace,
)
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
    vector_hits = await _vector_hits(question.strip(), spaces, limit)
    for hit in vector_hits:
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
            "vector_hits": len(vector_hits),
            "kb_ids": kb_ids,
            "space_ids": [space.id for space in spaces],
            "space_name": _scope_name(space_id, spaces),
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
        "vector_hits": len(vector_hits),
        "kb_ids": kb_ids,
        "space_ids": [space.id for space in spaces],
        "space_name": _scope_name(space_id, spaces),
        "queries": outcome.get("queries", []),
        "stats": await _scope_stats(spaces),
        "_context_sections": picked,
    }


def _scope_name(space_id: int | None, spaces: List[WikiSpace]) -> str:
    """全部空间时不要拼三个库名——表格列放不下，也会让“空间”这一列失去辨识度。"""
    if space_id:
        return spaces[0].name if spaces else ""
    return f"全部空间（{len(spaces)} 个库）" if spaces else "全部空间"


async def _scope_stats(spaces: List[WikiSpace]) -> dict:
    """给前端显示的规模：几个页面、几个小节。让人知道答案背后有多少内容。"""
    return {
        "spaces": len(spaces),
        "pages": sum(space.page_count or 0 for space in spaces),
        "sections": sum(space.section_count or 0 for space in spaces),
    }


def _run_no() -> str:
    """运行编号：WQ + 时间 + 6 位随机，列表里按它认人。"""
    return "WQ" + now().strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:6].upper()


def _dump(data) -> str:
    # 步骤入参/结果可能是一整页小节，落库前截断，别把表撑爆
    text = json.dumps(data, ensure_ascii=False, default=str)
    return text if len(text) <= 8000 else text[:8000] + "…"


async def _write_step(
    run_id: int,
    index: int,
    step_name: str,
    node: str,
    request,
    response,
    cost: int | None = None,
    status: str = "成功",
    error: str | None = None,
    bill: dict | None = None,
) -> None:
    """记一条链路步骤。写失败不影响问答本身，只丢一条明细。"""
    try:
        await WikiAskStep.create(
            run_id=run_id,
            step_index=index,
            step_name=step_name,
            node_name=node,
            request_params=_dump(request),
            response_result=_dump(response),
            step_status=status,
            error_message=error,
            cost_millis=cost,
            prompt_tokens=(bill or {}).get("prompt_tokens", 0),
            completion_tokens=(bill or {}).get("completion_tokens", 0),
            cached_tokens=(bill or {}).get("cached_tokens", 0),
            cost=Decimal(str((bill or {}).get("cost", 0))),
            model_name=(bill or {}).get("model_name") or None,
        )
    except Exception:  # noqa: BLE001 记录是旁路，不能反过来打断回答
        pass


async def _fail(run: WikiAskRun | None, message: str, answer: str = "") -> None:
    if run is None:
        return
    try:
        run.status = "失败"
        run.error_message = message[:500]
        run.answer = answer or run.answer
        await run.save()
    except Exception:  # noqa: BLE001
        pass


async def answer_stream(
    question: str,
    space_id: int | None = None,
    history: List[dict] | None = None,
    user_id: int | None = None,
) -> AsyncGenerator[dict, None]:
    """SSE：citations 先发（页面先渲染引用），再逐字发答案，最后 done。

    全程落 wiki_ask_run / wiki_ask_step：检索、选证、上下文、Prompt、生成、
    完成各记一步，管理台的「Wiki 调用链路」按运行号回放。
    """
    started = now()
    run = None
    meter = None
    answer_text = ""
    try:
        run = await WikiAskRun.create(
            run_no=_run_no(),
            user_id=user_id,
            space_id=space_id or None,
            question=(question or "").strip()[:1000],
            status="运行中",
        )
        # 这次问答里所有模型调用的 token 都会累到这个计量器上
        meter = usage.start()

        found = await locate_sections(question, space_id)
        sections = found["sections"]
        run.space_name = found.get("space_name")
        run.chunks = found["chunks"]
        await run.save(update_fields=["space_name", "chunks"])
        await _write_step(
            run.id, 1, "检索 Wiki 小节", "retrieve",
            {"question": question, "space_id": space_id, "kb_ids": found.get("kb_ids")},
            {
                "vector_hits": found.get("vector_hits", 0),
                "chunk_hits": found["chunks"],
                "queries": found.get("queries", []),
                "min_score": MIN_SECTION_SCORE,
            },
            cost_millis(started),
        )

        if not sections:
            text = NO_HIT_ANSWER
            answer_text = text
            yield _event("delta", {"text": text})
            await _write_step(
                run.id, 2, "无命中兜底", "fallback",
                {"min_score": MIN_SECTION_SCORE},
                {"reason": "最高分低于阈值，不调用模型"},
                cost_millis(started),
            )
            total = cost_millis(started)
            run.status = "无命中"
            run.answer = text
            run.sections_count = 0
            run.cost_millis = total
            await run.save()
            yield _event(
                "done",
                {
                    "sections": 0,
                    "chunks": found["chunks"],
                    "cost_millis": total,
                    "stats": found.get("stats", {}),
                    "run_id": run.id,
                    "cost": 0,
                    "kb_cost": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cached_tokens": 0,
                },
            )
            return

        # 引用的页面在成稿时花了多少，就是这次回答的「知识库价格」
        page_ids = sorted({item.get("page_id") for item in sections if item.get("page_id")})
        kb_cost = 0.0
        if page_ids:
            pages = await WikiPage.filter(id__in=page_ids).values("id", "build_cost")
            kb_cost = round(sum(float(page.get("build_cost") or 0) for page in pages), 6)

        await _write_step(
            run.id, 2, "选定小节", "select",
            {"min_score": MIN_SECTION_SCORE, "limit": MAX_SECTIONS, "per_page": MAX_SECTIONS_PER_PAGE},
            {
                "sections": [
                    {k: item.get(k) for k in ("no", "page_title", "heading", "score")}
                    for item in sections
                ],
                "kb_cost": kb_cost,
            },
            cost_millis(started),
        )
        yield _event(
            "citations",
            {"sections": sections, "chunks": found["chunks"], "stats": found.get("stats", {})},
        )

        context = build_wiki_context(found["_context_sections"])
        run.context_chars = len(context)
        run.sections_count = len(sections)
        await run.save(update_fields=["context_chars", "sections_count"])
        await _write_step(
            run.id, 3, "拼装上下文", "context",
            {"sections": len(sections), "budget": MAX_CONTEXT_CHARS},
            {"chars": len(context), "section_chars": [item["char_count"] for item in sections]},
            cost_millis(started),
        )

        prompt = await prompt_loader.render(
            "WIKI_ANSWER",
            context=context,
            question=question.strip(),
            history=format_history(history),
        )
        await _write_step(
            run.id, 4, "渲染 Prompt", "prompt",
            {"code": "WIKI_ANSWER", "history_turns": len(history or [])},
            {"chars": len(prompt)},
            cost_millis(started),
        )

        config = await model_factory.load_enabled(model_factory.CHAT)
        model = model_factory.build_chat_model(config)
        gen_start = now()
        first_token_ms = None
        async for chunk in model.astream(prompt):
            text = str(chunk.content or "")
            if not text:
                continue
            if first_token_ms is None:
                first_token_ms = cost_millis(started)
                run.first_token_millis = first_token_ms
                await run.save(update_fields=["first_token_millis"])
            answer_text += text
            yield _event("delta", {"text": text})

        # 生成阶段结束：把这次调用的 token 归到「模型生成」这一步
        gen_bill = usage.summarize(meter.consume())
        await _write_step(
            run.id, 5, "模型生成", "generate",
            {
                "model": str(getattr(config, "model_name", None) or getattr(config, "model", "") or ""),
                "first_token_ms": first_token_ms,
            },
            {
                "chars": len(answer_text),
                "stream_cost_ms": cost_millis(gen_start),
                "prompt_tokens": gen_bill["prompt_tokens"],
                "cached_tokens": gen_bill["cached_tokens"],
                "completion_tokens": gen_bill["completion_tokens"],
                "cost": gen_bill["cost"],
            },
            cost_millis(gen_start),
            bill=gen_bill,
        )

        total = cost_millis(started)
        bill = meter.summary()
        run.status = "已完成"
        run.answer = answer_text
        run.cost_millis = total
        run.citations = _dump(sections)
        run.prompt_tokens = bill["prompt_tokens"]
        run.completion_tokens = bill["completion_tokens"]
        run.cached_tokens = bill["cached_tokens"]
        run.cost = Decimal(str(bill["cost"]))
        run.kb_cost = Decimal(str(kb_cost))
        run.model_name = bill["model_name"] or None
        await run.save()
        await _write_step(
            run.id, 6, "完成", "done",
            {"sections": len(sections)},
            {"cost_millis": total, "answer_chars": len(answer_text), "cost": bill["cost"], "kb_cost": kb_cost},
            total,
        )
        yield _event(
            "done",
            {
                "sections": len(sections),
                "chunks": found["chunks"],
                "cost_millis": total,
                "stats": found.get("stats", {}),
                "run_id": run.id,
                "cost": bill["cost"],
                "kb_cost": kb_cost,
                "prompt_tokens": bill["prompt_tokens"],
                "cached_tokens": bill["cached_tokens"],
                "completion_tokens": bill["completion_tokens"],
            },
        )
    except CustomException as exc:
        await _fail(run, exc.message, answer_text)
        yield _event("error", {"message": exc.message})
    except Exception as exc:  # noqa: BLE001 面向使用者的兜底，细节留在后端日志
        await _fail(run, str(exc), answer_text)
        yield _event("error", {"message": f"回答失败：{exc}"})
    finally:
        if meter is not None:
            usage.stop()
        # 浏览器中途关页面时生成器被取消，走到这里把“运行中”收成“已停止”
        if run is not None and run.status == "运行中":
            try:
                run.status = "已停止"
                run.answer = answer_text or run.answer
                await run.save()
            except Exception:  # noqa: BLE001
                pass


async def select_runs(
    status: str = "",
    space_id: int | None = None,
    keyword: str = "",
    page_num: int = 1,
    page_size: int = 10,
) -> "PageInfo":
    """Wiki 问答运行记录列表，字段和 Agent 运行记录对齐，方便并排看。"""
    from common.result import PageInfo

    query = WikiAskRun.all()
    if status:
        query = query.filter(status=status)
    if space_id:
        query = query.filter(space_id=space_id)
    if keyword:
        query = query.filter(question__icontains=keyword)
    total = await query.count()
    rows = (
        await query.order_by("-id")
        .offset(max(page_num - 1, 0) * page_size)
        .limit(page_size)
    )
    return PageInfo(
        total=total,
        list=[
            {
                "id": row.id,
                "run_no": row.run_no,
                "space_name": row.space_name,
                "question": row.question,
                "status": row.status,
                "sections_count": row.sections_count,
                "chunks": row.chunks,
                "context_chars": row.context_chars,
                "first_token_millis": row.first_token_millis,
                "error_message": row.error_message,
                "cost_millis": row.cost_millis,
                "cost": float(row.cost or 0),
                "kb_cost": float(row.kb_cost or 0),
                "prompt_tokens": row.prompt_tokens,
                "completion_tokens": row.completion_tokens,
                "cached_tokens": row.cached_tokens,
                "model_name": row.model_name,
                "create_time": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
            }
            for row in rows
        ],
    )


async def select_steps(run_id: int) -> dict:
    """一次问答的完整链路：运行头 + 步骤时间线 + 答案与引用回放。"""
    from common.exception_handler import CustomException as _CustomException

    run = await WikiAskRun.get_or_none(id=run_id)
    if run is None:
        raise _CustomException("运行记录不存在")
    steps = await WikiAskStep.filter(run_id=run_id).order_by("step_index")
    return {
        "run": {
            "id": run.id,
            "run_no": run.run_no,
            "space_name": run.space_name,
            "question": run.question,
            "status": run.status,
            "sections_count": run.sections_count,
            "chunks": run.chunks,
            "context_chars": run.context_chars,
            "first_token_millis": run.first_token_millis,
            "cost_millis": run.cost_millis,
            "error_message": run.error_message,
            "answer": run.answer,
            "cost": float(run.cost or 0),
            "kb_cost": float(run.kb_cost or 0),
            "prompt_tokens": run.prompt_tokens,
            "completion_tokens": run.completion_tokens,
            "cached_tokens": run.cached_tokens,
            "model_name": run.model_name,
            "create_time": run.create_time.strftime("%Y-%m-%d %H:%M:%S") if run.create_time else "",
        },
        "citations": json.loads(run.citations) if run.citations else [],
        "steps": [
            {
                "id": step.id,
                "step_index": step.step_index,
                "step_name": step.step_name,
                "node_name": step.node_name,
                "request_params": step.request_params,
                "response_result": step.response_result,
                "step_status": step.step_status,
                "error_message": step.error_message,
                "cost_millis": step.cost_millis,
                "cost": float(step.cost or 0),
                "prompt_tokens": step.prompt_tokens,
                "completion_tokens": step.completion_tokens,
                "cached_tokens": step.cached_tokens,
                "model_name": step.model_name,
            }
            for step in steps
        ],
    }
