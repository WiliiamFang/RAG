"""DeepSeek 官方价目表 + 分项计费。

价格来源：https://api-docs.deepseek.com/zh-cn/quick_start/pricing/（2026-12 抓取）

    模型              缓存命中      缓存未命中     输出
    deepseek-flash    0.02 元/M     1.00 元/M     4.00 元/M
    deepseek-v4-pro   0.15 元/M     4.50 元/M    13.50 元/M

高峰时段单价是闲时的 2 倍：北京时间周一至周五 9:00-12:00、14:00-18:00，
其余时间（含周末与法定节假日）按闲时计价。

项目实际启用的对话模型是通义千问（qwen-plus，DashScope 兼容接口），
这里只按用户要求用 DeepSeek 的公开价目做估算，页面会标注"按 DeepSeek 价格估算"。
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")

# 元 / 百万 tokens（闲时价）
PRICES = {
    "deepseek-flash": {"hit": 0.02, "miss": 1.00, "out": 4.00},
    "deepseek-v4-pro": {"hit": 0.15, "miss": 4.50, "out": 13.50},
}

PEAK_HOURS = ((9, 12), (14, 18))


def is_peak(at: datetime | None = None) -> bool:
    """当前是否 DeepSeek 的高峰时段（北京时间）。"""
    moment = at or datetime.now(SHANGHAI)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=SHANGHAI)
    moment = moment.astimezone(SHANGHAI)
    if moment.weekday() >= 5:  # 周六周日全天闲时
        return False
    hour = moment.hour
    return any(start <= hour < end for start, end in PEAK_HOURS)


def resolve_model(model_name: str | None) -> str:
    """把配置里的模型名映射到价目表里的档位。

    只认 deepseek 的两档；qwen 等其它模型统一按 flash 档估算，
    免得页面上出现"价格 0"让人误以为是免费。
    """
    name = (model_name or "").lower()
    if "pro" in name and "deepseek" in name:
        return "deepseek-v4-pro"
    return "deepseek-flash"


def price_of(model_name: str | None, at: datetime | None = None) -> dict:
    key = resolve_model(model_name)
    base = PRICES[key]
    multiplier = 2.0 if is_peak(at) else 1.0
    return {
        "priced_as": key,
        "peak": multiplier > 1.0,
        "hit": base["hit"] * multiplier,
        "miss": base["miss"] * multiplier,
        "out": base["out"] * multiplier,
    }


def cost_of(
    model_name: str | None,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
    at: datetime | None = None,
) -> dict:
    """按"缓存命中 / 未命中 / 输出"三段计价，返回分项与合计（元）。"""
    price = price_of(model_name, at)
    prompt = max(int(prompt_tokens or 0), 0)
    cached = min(max(int(cached_tokens or 0), 0), prompt)
    output = max(int(completion_tokens or 0), 0)
    miss = prompt - cached

    hit_cost = cached / 1_000_000 * price["hit"]
    miss_cost = miss / 1_000_000 * price["miss"]
    out_cost = output / 1_000_000 * price["out"]
    return {
        "priced_as": price["priced_as"],
        "peak": price["peak"],
        "unit": {"hit": price["hit"], "miss": price["miss"], "out": price["out"]},
        "prompt_tokens": prompt,
        "cached_tokens": cached,
        "miss_tokens": miss,
        "completion_tokens": output,
        "hit_cost": round(hit_cost, 6),
        "miss_cost": round(miss_cost, 6),
        "out_cost": round(out_cost, 6),
        "total": round(hit_cost + miss_cost + out_cost, 6),
    }
