"""Wiki 读接口 + Wiki 问答。

本期做“看”和“问”：空间/页面/小节/来源都是只读；问答只依据 wiki 小节回答，
证据单位是小节而不是片段，回答里带可点击的小节引用。
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from common.auth import get_current_user
from common.result import Result
from models import User
from service import wiki_qa_service, wiki_service

router = APIRouter(prefix="/wiki")


class HistoryItem(BaseModel):
    role: str = "user"
    content: str = ""


class AskPayload(BaseModel):
    question: str = ""
    # 不传表示在所有空间里问；传了就只在这个知识库空间里找
    space_id: int | None = None
    # 多轮追问时带上前几轮，模型才知道“它”指的是什么
    history: list[HistoryItem] = []


@router.get("/space/list")
async def space_list(_: User = Depends(get_current_user)):
    # 管理台的 wiki 菜单需要登录；普通用户看不到入口，这里用 get_current_user 即可
    return Result.success(await wiki_service.list_spaces())


@router.get("/page/list")
async def page_list(
    space_id: int,
    keyword: str = "",
    _: User = Depends(get_current_user),
):
    # 页面数量是几十到几百的量级，左侧树一次全量返回，不做分页
    return Result.success(await wiki_service.list_pages(space_id, keyword))


@router.get("/page/detail/{page_id}")
async def page_detail(page_id: int, _: User = Depends(get_current_user)):
    # 返回 page + sections + 出处摘要 + 上下页，前端一次渲染完
    return Result.success(await wiki_service.get_page(page_id))


@router.get("/section/sources/{section_id}")
async def section_sources(section_id: int, _: User = Depends(get_current_user)):
    # 点“出处”角标时取完整原文，避免详情接口把整篇文档带回来
    return Result.success(await wiki_service.list_sources(section_id))


@router.post("/ask")
async def ask(payload: AskPayload, _: User = Depends(get_current_user)):
    """Wiki 问答：sse 流式返回 citations → delta → done。"""
    history = [item.model_dump() for item in payload.history]
    return EventSourceResponse(
        wiki_qa_service.answer_stream(payload.question, payload.space_id, history)
    )
