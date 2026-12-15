"""成本核算：价目表、高峰判定与三段计价都是纯函数，直接算数对就行。"""

from datetime import datetime
from zoneinfo import ZoneInfo

from ai import pricing, usage

SHANGHAI = ZoneInfo("Asia/Shanghai")
# 2026-12-15 是周二：10:00 高峰、20:00 闲时
PEAK_AT = datetime(2026, 12, 15, 10, 0, tzinfo=SHANGHAI)
OFF_PEAK_AT = datetime(2026, 12, 15, 20, 0, tzinfo=SHANGHAI)
WEEKEND_AT = datetime(2026, 12, 19, 10, 0, tzinfo=SHANGHAI)


def test_peak_hours():
    assert pricing.is_peak(PEAK_AT) is True
    assert pricing.is_peak(OFF_PEAK_AT) is False
    # 周末即使落在 10 点也按闲时
    assert pricing.is_peak(WEEKEND_AT) is False


def test_unknown_model_falls_back_to_flash():
    # qwen-plus 不在 DeepSeek 价目表里，按 flash 档估算，不能算出 0 元
    assert pricing.resolve_model("qwen-plus") == "deepseek-flash"
    assert pricing.resolve_model("deepseek-v4-pro") == "deepseek-v4-pro"


def test_cost_peak_vs_off_peak():
    peak = pricing.cost_of("qwen-plus", 1000, 500, 200, at=PEAK_AT)
    # 200 命中 0.04 + 800 未命中 2 + 500 输出 8，都按元/百万
    assert peak["hit_cost"] == 0.000008
    assert peak["miss_cost"] == 0.0016
    assert peak["out_cost"] == 0.004
    assert peak["total"] == 0.005608

    off = pricing.cost_of("qwen-plus", 1000, 500, 200, at=OFF_PEAK_AT)
    assert off["total"] == 0.002804


def test_cached_tokens_cannot_exceed_prompt():
    bill = pricing.cost_of("deepseek-flash", 100, 10, 500, at=OFF_PEAK_AT)
    assert bill["cached_tokens"] == 100
    assert bill["miss_tokens"] == 0


def test_summarize_merges_and_prices():
    meter = usage.UsageMeter()
    meter.add(usage.UsageEntry("qwen-plus", 100, 20, 40))
    meter.add(usage.UsageEntry("qwen-plus", 50, 5, 0))
    bill = usage.summarize(meter.entries)
    # 两笔调用合并成 150 输入 / 25 输出 / 40 命中
    assert bill["prompt_tokens"] == 150
    assert bill["completion_tokens"] == 25
    assert bill["cached_tokens"] == 40
    assert bill["cost"] > 0
