"""Wiki 知识库接口。

只读为主：空间列表、页面列表、页面详情、小节出处。
接口挂在 /wiki 下，由 main.py 的包扫描自动注册，不需要改入口文件。
"""

from fastapi import APIRouter, Depends

from common.auth import get_current_user
from common.result import Result
from models import User
from service import wiki_service

router = APIRouter(prefix="/wiki")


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
