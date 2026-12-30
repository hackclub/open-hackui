"""
title: Email Guard
description: Stops normal users from looking up other people's email addresses.
version: 1.0.0
"""
# Open WebUI lets every approved user search all users and see their email address,
# and has no setting to turn that off. This puts our own version of those two pages
# in front of Open WebUI's. Test it again after every Open WebUI update!

import logging

from fastapi import Depends
from fastapi.routing import APIRoute
from open_webui.models.users import UserInfoListResponse, UserInfoResponse
from open_webui.internal.db import get_async_db_context
from open_webui.routers import users
from open_webui.utils.auth import get_verified_user

log = logging.getLogger(__name__)
NAMES = ("email_guard_search", "email_guard_info")


async def search(
    query: str | None = None,
    order_by: str | None = None,
    direction: str | None = None,
    page: int | None = 1,
    user=Depends(get_verified_user),
):
    if user.role != "admin":
        return {"users": [], "total": 0}
    return await users.Users.get_users(
        filter={"archived": False, **({"query": query} if query else {})},
        sort={"order_by": order_by, "direction": direction},
        skip=(max(1, page or 1) - 1) * users.PAGE_ITEM_COUNT,
        limit=users.PAGE_ITEM_COUNT,
    )


async def info(user_id: str, user=Depends(get_verified_user)):
    async with get_async_db_context() as db:
        found = await users.get_user_info_by_id(user_id, user=user, db=db)
    if user.role != "admin" and user.id != user_id:
        found.email = ""
    return found


def protect(app):
    routes = app.router.routes
    routes[:] = [r for r in routes if getattr(r, "name", None) not in NAMES]
    routes[:0] = [
        APIRoute("/api/v1/users/search", search, methods=["GET"], name=NAMES[0], response_model=UserInfoListResponse),
        APIRoute("/api/v1/users/{user_id}/info", info, methods=["GET"], name=NAMES[1], response_model=UserInfoResponse),
    ]
    log.info("Email Guard: active")


class Event:
    async def event(self, event: dict, __app__):
        if not any(getattr(r, "endpoint", None) is search for r in __app__.router.routes):
            protect(__app__)
