"""生成一篇带图的演示 PDF，并走真实上传 + 抽图接口。

用途：管理台「v2 · 多模态与图谱 → 多模态元素」里没有图片元素时，
跑一次这个脚本，知识库 206（产品技术知识库）下会多一篇「多模态演示」文档，
里面有 3 张示意图，可以直接用来试「文字找图 / 以图搜图」。

用法（在 fastapi-app 目录下，服务需已启动）：
    .venv\\Scripts\\python.exe scripts\\seed_v2_demo.py
"""

import io
import json
import os
import sys

import httpx
import pymupdf

BASE = "http://127.0.0.1:9090"
KB_ID = 206
DOC_NAME = "多模态演示：架构图与流程图"


def _diagram(title: str, blocks: list[tuple[str, str]]) -> bytes:
    """画一张示意图并渲染成 PNG：标题 + 若干方框。"""
    doc = pymupdf.open()
    page = doc.new_page(width=480, height=320)
    page.insert_text((24, 32), title, fontsize=16)
    y = 70
    for name, color in blocks:
        rect = pymupdf.Rect(24, y, 456, y + 44)
        page.draw_rect(rect, color=None, fill=_rgb(color), width=0)
        page.insert_text((36, y + 28), name, fontsize=12, color=(0, 0, 0))
        y += 58
    pix = page.get_pixmap(dpi=120)
    data = pix.tobytes("png")
    doc.close()
    return data


def _rgb(name: str) -> tuple[float, float, float]:
    palette = {
        "blue": (0.85, 0.91, 0.98),
        "green": (0.87, 0.95, 0.88),
        "orange": (0.99, 0.92, 0.82),
    }
    return palette.get(name, (0.92, 0.92, 0.92))


def build_pdf() -> bytes:
    """三页 PDF，每页一张图，模拟「架构图 / 检索流程图 / 评测流程图」。"""
    images = [
        _diagram("RAG 平台架构", [("接入层：Vue3 管理台", "blue"), ("服务层：FastAPI + LangGraph", "green"), ("存储层：MySQL / PGVector", "orange")]),
        _diagram("在线检索链路", [("问题改写 → HyDE", "blue"), ("混合检索：向量 + BM25", "green"), ("重排 → 生成 → 幻觉校验", "orange")]),
        _diagram("离线评测链路", [("评测集 → 批量任务", "blue"), ("四指标 LLM-as-judge", "green"), ("报告对比 → 调参回归", "orange")]),
    ]
    doc = pymupdf.open()
    for index, png in enumerate(images, start=1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((48, 48), f"图 {index}：示意图", fontsize=13)
        page.insert_image(pymupdf.Rect(48, 70, 548, 400), stream=png)
        page.insert_text((48, 440), "本页用于演示多模态元素的抽取与检索。", fontsize=11)
    buffer = io.BytesIO()
    doc.save(buffer)
    doc.close()
    return buffer.getvalue()


def main() -> None:
    data = build_pdf()
    with httpx.Client(base_url=BASE, timeout=120) as client:
        login = client.post("/login", json={"username": "admin", "password": "admin"}).json()
        token = (login.get("data") or {}).get("token")
        if not token:
            raise SystemExit(f"登录失败：{login.get('msg')}")
        headers = {"token": token}

        upload = client.post(
            "/files/upload",
            files={"file": ("v2-demo.pdf", data, "application/pdf")},
            headers=headers,
        ).json()
        payload = upload.get("data")
        # /files/upload 返回的是下载地址，形如 /files/download/v2-demo.pdf
        file_url = payload if isinstance(payload, str) else (payload or {}).get("fileUrl")
        file_name = (payload if isinstance(payload, str) else (payload or {}).get("fileName") or "").rsplit("/", 1)[-1]
        if not file_name:
            raise SystemExit(f"上传失败：{json.dumps(upload, ensure_ascii=False)[:200]}")

        existing = client.get(
            "/knowledgeDocument/selectPage",
            params={"kbId": KB_ID, "name": DOC_NAME, "page_num": 1, "page_size": 10},
            headers=headers,
        ).json()
        rows = (existing.get("data") or {}).get("list") or []
        if rows:
            document_id = rows[0]["id"]
            print(f"文档已存在，直接复用：id={document_id}")
        else:
            added = client.post(
                "/knowledgeDocument/add",
                json={
                    "kb_id": KB_ID,
                    "name": DOC_NAME,
                    "file_name": file_name,
                    "file_url": file_url,
                    "file_type": "pdf",
                    "file_size": len(data),
                },
                headers=headers,
            ).json()
            if added.get("code") != "200":
                raise SystemExit(f"新增文档失败：{json.dumps(added, ensure_ascii=False)[:200]}")
            docs = client.get(
                "/knowledgeDocument/selectPage",
                params={"kbId": KB_ID, "name": DOC_NAME, "page_num": 1, "page_size": 10},
                headers=headers,
            ).json()
            document_id = docs["data"]["list"][0]["id"]
            print(f"已新增文档：id={document_id}，文件={file_name}")

        result = client.post(f"/graph/element/ingest/{document_id}", headers=headers).json()
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
