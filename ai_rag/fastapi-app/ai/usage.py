"""LLM token 用量采集。

所有对话模型都从 ai.model_factory.build_chat_model 构造，工厂里给每个
实例挂一个 UsageCallback；模型调用结束时（ainvoke 的整包结果、astream 的
最后一帧）会触发 on_llm_end，从 llm_output / usage_metadata 里取 token 数，
累加到当前上下文的 UsageMeter 上。

用量按 asyncio 上下文隔离：一次问答在同一个上下文里跑，所以检索改写、
相关性判定、生成、评测这些调用会自然归到同一次运行；不同请求之间互不串。
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field

from langchain_core.callbacks import BaseCallbackHandler

from ai import pricing


@dataclass
class UsageEntry:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0


@dataclass
class UsageMeter:
    entries: list[UsageEntry] = field(default_factory=list)
    _pending: list[UsageEntry] = field(default_factory=list)

    def add(self, entry: UsageEntry) -> None:
        """记录一次模型调用。全 0 的调用不计，免得污染平均单价。"""
        if not (entry.prompt_tokens or entry.completion_tokens):
            return
        self.entries.append(entry)
        self._pending.append(entry)

    def consume(self) -> list[UsageEntry]:
        """取走自上次 consume 以来的调用，用于把用量归到某一步。"""
        delta, self._pending = self._pending, []
        return delta

    def summary(self, at=None) -> dict:
        return summarize(self.entries, at)


def summarize(entries: list[UsageEntry], at=None) -> dict:
    """把若干次调用汇总成三段计价（命中 / 未命中 / 输出）。"""
    prompt = sum(e.prompt_tokens for e in entries)
    cached = sum(e.cached_tokens for e in entries)
    completion = sum(e.completion_tokens for e in entries)
    model = entries[0].model if entries else ""
    bill = pricing.cost_of(model, prompt, completion, cached, at)
    return {
        "model_name": model,
        "prompt_tokens": bill["prompt_tokens"],
        "cached_tokens": bill["cached_tokens"],
        "completion_tokens": bill["completion_tokens"],
        "cost": bill["total"],
        "bill": bill,
    }


_current: contextvars.ContextVar[UsageMeter | None] = contextvars.ContextVar(
    "llm_usage_meter", default=None
)


def start() -> UsageMeter:
    """开启一个计量器，返回它；调用方负责在结束时 stop()。"""
    meter = UsageMeter()
    _current.set(meter)
    return meter


def stop() -> None:
    _current.set(None)


def current() -> UsageMeter | None:
    return _current.get()


def _pick(meta: dict) -> tuple[int, int, int]:
    """从各种 usage 结构里取 (输入, 输出, 命中缓存)。"""
    if not isinstance(meta, dict):
        return 0, 0, 0
    prompt = meta.get("prompt_tokens") or meta.get("input_tokens") or 0
    output = meta.get("completion_tokens") or meta.get("output_tokens") or 0
    details = meta.get("prompt_tokens_details") or meta.get("input_token_details") or {}
    cached = 0
    if isinstance(details, dict):
        cached = details.get("cached_tokens") or details.get("cache_read") or 0
    return int(prompt), int(output), int(cached)


def _extract(response) -> tuple[int, int, int]:
    """兼容 ChatOpenAI 的 llm_output 与消息上的 usage_metadata 两种形态。"""
    output = getattr(response, "llm_output", None)
    if isinstance(output, dict):
        usage = output.get("token_usage") or output.get("usage")
        if usage:
            return _pick(usage)
    generations = getattr(response, "generations", None) or []
    if generations and generations[0]:
        message = getattr(generations[0][0], "message", None)
        meta = getattr(message, "usage_metadata", None)
        if meta:
            return _pick(meta)
        response_meta = getattr(message, "response_metadata", None) or {}
        usage = response_meta.get("token_usage") if isinstance(response_meta, dict) else None
        if usage:
            return _pick(usage)
    return 0, 0, 0


class UsageCallback(BaseCallbackHandler):
    """挂在模型实例上的记账回调；没有计量器时静默跳过。"""

    def __init__(self, model_name: str):
        self.model_name = model_name

    def on_llm_end(self, response, **kwargs) -> None:
        meter = _current.get()
        if meter is None:
            return
        try:
            prompt, completion, cached = _extract(response)
        except Exception:  # 记账失败绝不能拖垮问答
            return
        meter.add(UsageEntry(self.model_name, prompt, completion, cached))
