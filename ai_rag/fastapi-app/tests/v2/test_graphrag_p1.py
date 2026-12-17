"""v2 P1 的纯函数单测：开关、维度、多模态请求体、元素序列化。

不连数据库、不发网络请求，跑得快；真实链路靠 scripts/seed_v2_demo.py
加管理台操作验证。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.model_factory import MultimodalEmbedder  # noqa: E402
from graphrag import config as graphrag_config  # noqa: E402
from graphrag import store  # noqa: E402
from graphrag.element_service import element_dict  # noqa: E402
from models import ElementImage  # noqa: E402


def test_flag_reads_env(monkeypatch):
    """开关只认 true/1/yes/on，其他一律关，避免手滑写错就默认打开。"""
    monkeypatch.setenv("V2_TEST_FLAG", "true")
    assert graphrag_config._flag("V2_TEST_FLAG", False) is True
    monkeypatch.setenv("V2_TEST_FLAG", "off")
    assert graphrag_config._flag("V2_TEST_FLAG", True) is False
    monkeypatch.delenv("V2_TEST_FLAG")
    assert graphrag_config._flag("V2_TEST_FLAG", False) is False


def test_vector_dimension_env(monkeypatch):
    monkeypatch.delenv("MULTIMODAL_VECTOR_DIM", raising=False)
    assert store.vector_dimension() == 1024
    monkeypatch.setenv("MULTIMODAL_VECTOR_DIM", "1536")
    assert store.vector_dimension() == 1536


def test_multimodal_request_body():
    """OpenAI 兼容协议下，文本与图片分别组一种 item，图片内联成 data URL。"""

    class FakeConfig:
        base_url = "https://host/v1"
        api_key = "sk-test"
        model_name = "mm-embed"
        dimension = 8
        protocol = "OpenAI兼容"

    embedder = MultimodalEmbedder(FakeConfig())
    assert embedder.native is False
    assert embedder._openai_item({"text": "架构图"}) == {"type": "text", "text": "架构图"}
    item = embedder._openai_item({"image": "data:image/png;base64,AAA"})
    assert item["type"] == "image_url"
    assert item["image_url"]["url"].startswith("data:image/png;base64,")
    assert embedder._data_url(b"abc", "image/png") == "data:image/png;base64,YWJj"


def test_dashscope_base_url_switches_protocol():
    class FakeConfig:
        base_url = "https://dashscope.aliyuncs.com/api/v1"
        api_key = "sk-test"
        model_name = "multimodal-embedding-v1"
        dimension = 1024
        protocol = "OpenAI兼容"

    # 地址是百炼时即使协议写错也走原生，少一次排查
    assert MultimodalEmbedder(FakeConfig()).native is True


def test_element_dict_shape():
    element = ElementImage(
        id=7,
        document_id=12,
        kb_id=206,
        page_no=3,
        element_index=1,
        storage_path="graphrag/12/p3_1.png",
        width=480,
        height=320,
        ext="png",
        vector_status="已完成",
    )
    payload = element_dict(element)
    assert payload["id"] == 7
    assert payload["url"] == "/graph/element/file/7"
    assert payload["vector_status"] == "已完成"
    assert payload["page_no"] == 3


if __name__ == "__main__":
    pytest.main([__file__, "-q"])
