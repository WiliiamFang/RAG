"""计费中心。

财务口径的三件事：

    1. 现在是谁在花钱    —— 当前对话/向量/重排模型 + DeepSeek 公开价目
    2. 钱花在哪个库      —— 编译成本（页面写入）+ 问答成本（按空间归到知识库）
    3. 每一笔花在哪      —— 编译流水与问答流水合并成一张总账，可筛选、可分页

所有金额单位都是元，数据库里存 Decimal，接口统一转 float 返回。
编译成本只在 wiki_llm_compose 写入时记录（实测），历史页面由 backfill 估算，
流水里用 build_source 区分「实测 / 估算」，财务对账时能看出来。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from ai import pricing
from models import AiModelConfig, KnowledgeBase, WikiAskRun, WikiPage, WikiSpace
from ai.pricing import SHANGHAI

CHAT = "对话模型"
EMBEDDING = "向量模型"
RERANK = "重排模型"


def _f(value) -> float:
    """Decimal / None 统一转 float，金额保留 6 位。"""
    if value is None:
        return 0.0
    return round(float(value), 6)


def _day_start(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def _current_models() -> dict:
    models = {}
    for label, kind in ((CHAT, "chat"), (EMBEDDING, "embedding"), (RERANK, "rerank")):
        config = await AiModelConfig.get_or_none(model_type=label, enabled="是")
        if config is None:
            models[kind] = {"name": "-", "base_url": "", "priced": False}
            continue
        models[kind] = {
            "name": config.model_name or "-",
            "base_url": config.base_url or "",
            # 只有 deepseek 的模型能对上官网页价格
            "priced": "deepseek" in (config.model_name or "").lower(),
        }
    return models


def _price_table(chat_name: str) -> list[dict]:
    """价目表：闲时 / 高峰两行，单位元/百万 tokens。"""
    rows = []
    for key, base in pricing.PRICES.items():
        rows.append(
            {
                "model": key,
                "tier": "闲时",
                "hit": base["hit"],
                "miss": base["miss"],
                "out": base["out"],
                "current": pricing.resolve_model(chat_name) == key,
            }
        )
        rows.append(
            {
                "model": key,
                "tier": "高峰 ×2",
                "hit": round(base["hit"] * 2, 4),
                "miss": round(base["miss"] * 2, 4),
                "out": round(base["out"] * 2, 4),
                "current": False,
            }
        )
    return rows


async def summary() -> dict:
    """总览：当前模型、价目、KPI、口径说明。"""
    now = datetime.now(SHANGHAI)
    models = await _current_models()
    chat_name = models["chat"]["name"]
    price = pricing.price_of(chat_name, now)

    pages = await WikiPage.all()
    runs = await WikiAskRun.all()

    build_cost = sum(_f(p.build_cost) for p in pages)
    build_prompt = sum(p.build_prompt_tokens or 0 for p in pages)
    build_completion = sum(p.build_completion_tokens or 0 for p in pages)
    ask_cost = sum(_f(r.cost) for r in runs)
    cited_cost = sum(_f(r.kb_cost) for r in runs)
    prompt = sum(r.prompt_tokens or 0 for r in runs)
    completion = sum(r.completion_tokens or 0 for r in runs)
    cached = sum(r.cached_tokens or 0 for r in runs)

    today = _day_start(datetime.now())  # 库里存的是本地 naive 时间，不能拿带时区的 now 比
    month = today.replace(day=1)
    today_cost = sum(_f(r.cost) for r in runs if r.create_time and r.create_time >= today)
    today_cost += sum(_f(p.build_cost) for p in pages if p.update_time and p.update_time >= today)
    month_cost = sum(_f(r.cost) for r in runs if r.create_time and r.create_time >= month)
    month_cost += sum(_f(p.build_cost) for p in pages if p.update_time and p.update_time >= month)

    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "peak": price["peak"],
        "price_multiplier": 2.0 if price["peak"] else 1.0,
        "models": models,
        "priced_as": price["priced_as"],
        "price_table": _price_table(chat_name),
        "kpi": {
            "total_cost": round(build_cost + ask_cost, 6),
            "build_cost": round(build_cost, 6),
            "ask_cost": round(ask_cost, 6),
            "cited_cost": round(cited_cost, 6),
            "today_cost": round(today_cost, 6),
            "month_cost": round(month_cost, 6),
            "page_count": len(pages),
            "ask_runs": len(runs),
            "avg_ask_cost": round(ask_cost / len(runs), 6) if runs else 0.0,
            "build_prompt_tokens": build_prompt,
            "build_completion_tokens": build_completion,
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cached_tokens": cached,
            "cache_hit_rate": round(cached / prompt, 4) if prompt else 0.0,
        },
    }


async def by_kb() -> list[dict]:
    """按知识库归集：编译成本 + 问答成本 + 引用库成本 + 占比。

    问答成本按空间归属到知识库；没有限定空间的“跨库提问”单列一行，
    避免硬摊到某个库上。引用库成本是回答时引用页面当初的编译价，只做参考。
    """
    kbs = await KnowledgeBase.all()
    spaces = await WikiSpace.all()
    pages = await WikiPage.all()
    runs = await WikiAskRun.all()

    space_kb = {s.id: s.kb_id for s in spaces}
    space_name = {s.id: s.name for s in spaces}

    rows: dict[int, dict] = {}
    for kb in kbs:
        rows[kb.id] = {
            "kb_id": kb.id,
            "kb_name": kb.name,
            "pages": 0,
            "sections": 0,
            "build_tokens": 0,
            "build_cost": 0.0,
            "ask_runs": 0,
            "ask_cost": 0.0,
            "cited_cost": 0.0,
        }

    for page in pages:
        row = rows.get(page.kb_id)
        if row is None:
            continue
        row["pages"] += 1
        row["sections"] += page.section_count or 0
        row["build_tokens"] += (page.build_prompt_tokens or 0) + (page.build_completion_tokens or 0)
        row["build_cost"] += _f(page.build_cost)

    for run in runs:
        kb_id = space_kb.get(run.space_id) if run.space_id else None
        if kb_id is None:
            kb_id = 0
        row = rows.setdefault(
            kb_id,
            {
                "kb_id": kb_id,
                "kb_name": "跨库提问" if kb_id == 0 else space_name.get(run.space_id, f"知识库 {kb_id}"),
                "pages": 0,
                "sections": 0,
                "build_tokens": 0,
                "build_cost": 0.0,
                "ask_runs": 0,
                "ask_cost": 0.0,
                "cited_cost": 0.0,
            },
        )
        row["ask_runs"] += 1
        row["ask_cost"] += _f(run.cost)
        row["cited_cost"] += _f(run.kb_cost)

    total = sum(r["build_cost"] + r["ask_cost"] for r in rows.values())
    result = []
    for row in rows.values():
        cost = round(row["build_cost"] + row["ask_cost"], 6)
        result.append(
            {
                **{k: (round(v, 6) if isinstance(v, float) else v) for k, v in row.items()},
                "total_cost": cost,
                "share": round(cost / total, 4) if total else 0.0,
            }
        )
    result.sort(key=lambda r: r["total_cost"], reverse=True)
    return result


async def trend(days: int = 14) -> list[dict]:
    """最近 N 天支出：编译 + 问答，按天补齐，图表不用自己补 0。"""
    days = max(1, min(int(days or 14), 90))
    now = datetime.now(SHANGHAI)
    start = _day_start(now) - timedelta(days=days - 1)

    buckets: dict[str, dict] = {}
    for i in range(days):
        day = start + timedelta(days=i)
        key = day.strftime("%Y-%m-%d")
        buckets[key] = {"date": key, "label": day.strftime("%m-%d"), "build_cost": 0.0, "ask_cost": 0.0}

    def _key(moment: datetime | None) -> str | None:
        if moment is None:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=SHANGHAI)
        return moment.astimezone(SHANGHAI).strftime("%Y-%m-%d")

    for page in await WikiPage.all():
        key = _key(page.update_time)
        if key in buckets:
            buckets[key]["build_cost"] += _f(page.build_cost)
    for run in await WikiAskRun.all():
        key = _key(run.create_time)
        if key in buckets:
            buckets[key]["ask_cost"] += _f(run.cost)

    result = []
    for bucket in buckets.values():
        bucket["build_cost"] = round(bucket["build_cost"], 6)
        bucket["ask_cost"] = round(bucket["ask_cost"], 6)
        bucket["total"] = round(bucket["build_cost"] + bucket["ask_cost"], 6)
        result.append(bucket)
    return result


async def ledger(page_num: int = 1, page_size: int = 10, kind: str = "", kb_id: int | None = None) -> dict:
    """总账流水：编译一条、问答一条，按时间倒序，支持按类型与知识库筛选。"""
    page_num = max(1, int(page_num or 1))
    page_size = max(1, min(int(page_size or 10), 100))

    spaces = {s.id: s for s in await WikiSpace.all()}
    kb_names = {kb.id: kb.name for kb in await KnowledgeBase.all()}

    rows: list[dict] = []
    if kind in ("", "编译"):
        for page in await WikiPage.all():
            space = spaces.get(page.space_id)
            rows.append(
                {
                    "id": f"build-{page.id}",
                    "time": page.update_time.strftime("%Y-%m-%d %H:%M:%S") if page.update_time else "",
                    "sort_time": page.update_time,
                    "kind": "编译",
                    "kb_id": page.kb_id,
                    "kb_name": kb_names.get(page.kb_id, f"知识库 {page.kb_id}"),
                    "item": page.title,
                    "detail": f"{space.name if space else '未归属空间'} · {page.section_count or 0} 小节",
                    "prompt_tokens": page.build_prompt_tokens or 0,
                    "completion_tokens": page.build_completion_tokens or 0,
                    "cost": _f(page.build_cost),
                    "source": page.build_source or "实测",
                }
            )
    if kind in ("", "问答"):
        for run in await WikiAskRun.all():
            space = spaces.get(run.space_id) if run.space_id else None
            rows.append(
                {
                    "id": f"ask-{run.id}",
                    "time": run.create_time.strftime("%Y-%m-%d %H:%M:%S") if run.create_time else "",
                    "sort_time": run.create_time,
                    "kind": "问答",
                    "kb_id": space.kb_id if space else 0,
                    "kb_name": kb_names.get(space.kb_id, "跨库提问") if space else "跨库提问",
                    "item": run.question or "",
                    "detail": f"{run.space_name or '全部空间'} · 引用 {run.sections_count or 0} 节",
                    "prompt_tokens": run.prompt_tokens or 0,
                    "completion_tokens": run.completion_tokens or 0,
                    "cost": _f(run.cost),
                    "source": "实测",
                }
            )

    if kb_id is not None:
        rows = [r for r in rows if r["kb_id"] == kb_id]

    rows.sort(key=lambda r: r["sort_time"] or datetime.min, reverse=True)
    total = len(rows)
    start = (page_num - 1) * page_size
    page = rows[start : start + page_size]
    for row in page:
        row.pop("sort_time", None)

    return {
        "total": total,
        "page_num": page_num,
        "page_size": page_size,
        "sum_cost": round(sum(r["cost"] for r in rows), 6),
        "list": page,
    }
