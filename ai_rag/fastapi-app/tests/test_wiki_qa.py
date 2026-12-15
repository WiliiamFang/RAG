"""Wiki 问答的纯函数单测。

不连库、不调模型：只测“小节正文截断”和“资料段拼装”这两个会直接影响
引用编号与上下文预算的函数。接口链路（检索、SSE）在集成测试里覆盖。
"""

from service.wiki_qa_service import (
    MAX_CONTEXT_CHARS,
    MAX_SECTIONS,
    SECTION_CHAR_LIMIT,
    build_wiki_context,
    trim_section,
)


def _section(no: int, heading: str, content: str, page: str = "测试页面") -> dict:
    return {
        "no": no,
        "page_title": page,
        "heading": heading,
        "content_md": content,
    }


def test_trim_keeps_short_content():
    text = "保修期 12 个月，自签收日起算。"
    assert trim_section(text) == text


def test_trim_cuts_at_sentence_end():
    # 超过上限的正文要在句号处截断，不能切出半句话
    paragraph = "这是一句完整的话，用来验证截断点。" * 200
    assert len(paragraph) > SECTION_CHAR_LIMIT
    trimmed = trim_section(paragraph)
    assert len(trimmed) <= SECTION_CHAR_LIMIT
    assert trimmed.endswith("。")


def test_trim_handles_empty():
    assert trim_section(None) == ""
    assert trim_section("   ") == ""


def test_context_numbers_match_citations():
    # 资料段的【n】必须和 citations 里的 no 对齐，模型引用才不会串号
    sections = [
        _section(1, "保修范围", "整机保修 12 个月。"),
        _section(2, "报修方式", "拨打 400-820-9600。"),
    ]
    context = build_wiki_context(sections)
    assert "【1】《测试页面》 · 保修范围" in context
    assert "【2】《测试页面》 · 报修方式" in context
    assert context.index("【1】") < context.index("【2】")


def test_context_stops_before_budget_overrun():
    # 每节都接近上限时，超预算的小节整体不进 context，编号保持连续
    long_text = "内容。" * 600
    sections = [_section(index, f"小节{index}", long_text) for index in range(1, MAX_SECTIONS + 1)]
    context = build_wiki_context(sections)
    included = [index for index in range(1, MAX_SECTIONS + 1) if f"【{index}】" in context]
    assert included == list(range(1, len(included) + 1))
    assert len(context) <= MAX_CONTEXT_CHARS + 200
