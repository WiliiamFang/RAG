"""给历史 Wiki 页面补一份「写入时价格」估算。

成稿脚本（wiki_llm_compose.py）从本次改动起会记真实 token；本次改动之前
生成的页面没有用量数据，这里按正文字数估一个量级并标 build_source=估算，
页面上会带「估算」字样，不会伪装成实测值。

估算口径：中文 1 token ≈ 1.6 字；输入（提示词 + 资料 + 指令）按与正文同量级，
输出就是正文本身。
"""

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tortoise import Tortoise  # noqa: E402

from ai import pricing  # noqa: E402
from models.wiki import WikiPage  # noqa: E402
from settings import TORTOISE_ORM  # noqa: E402

CHARS_PER_TOKEN = 1.6


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    pages = await WikiPage.filter(build_source__isnull=True).order_by("id")
    for page in pages:
        chars = page.char_count or len(page.content_md or "")
        if chars <= 0:
            continue
        completion = max(int(chars / CHARS_PER_TOKEN), 1)
        prompt = completion
        bill = pricing.cost_of("deepseek-flash", prompt, completion, 0)
        await WikiPage.filter(id=page.id).update(
            build_prompt_tokens=prompt,
            build_completion_tokens=completion,
            build_cost=bill["total"],
            build_model="deepseek-flash",
            build_source="估算",
        )
        print(f"[估算] #{page.id} {page.title}：{chars} 字 → {completion} tokens / {bill['total']:.6f} 元")
    await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
