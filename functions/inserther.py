"""
title: Inserther
author: Open HackUI
description: On login, saves the user's Slack ID and gives them a direct connection to ai.hackclub.com.
version: 2.0.0
"""

import asyncio
import logging
import os
import re
import secrets
from collections import defaultdict
from typing import Literal

import aiohttp
from pydantic import BaseModel, Field

from open_webui.models.oauth_sessions import OAuthSessions
from open_webui.models.users import Users

log = logging.getLogger(__name__)

ME_URL = "https://auth.hackclub.com/api/v1/me"
KEYS_URL = "https://ai.hackclub.com/internal/keys"
TIMEOUT = aiohttp.ClientTimeout(total=15)

# Keys from Test mode, and the timestamped ones the old Inserther service made up.
FAKE_KEY = re.compile(r"sk_(test_|\d\d:\d\d:\d\d_)")


def merge_models(current: list, old: list, new: list) -> list:
    """Apply what changed between old and new to a user's own list. No duplicates."""
    removed = set(old) - set(new)
    added = [model for model in new if model not in old]
    merged = [model for model in current if model and model not in removed]
    # An empty list would show every model, including the expensive ones.
    return list(dict.fromkeys(merged + added)) or new


class Event:
    class Valves(BaseModel):
        MODE: Literal["off", "test", "real"] = Field(
            default="off",
            description="off: only save Slack IDs. test: add the connection with a fake key. "
            "real: get a key from ai.hackclub.com, also for users who still have a fake one.",
        )
        MODELS: str = Field(
            default="xiaomi/mimo-v2.5, qwen/qwen3.6-flash",
            description="Model IDs, separated by commas. Saving adds and removes the changed models for everyone.",
        )
        PROXY_URL: str = Field(
            default=os.getenv("PROXY_URL", ""),
            description="Host of the CORS proxy, without https://",
        )

    def __init__(self):
        self.valves = self.Valves()
        self.locks = defaultdict(asyncio.Lock)

    async def event(self, event: dict, __id__: str):
        name = event.get("event")
        subject_id = (event.get("subject") or {}).get("id")

        if name == "auth.logged_in" and subject_id:
            async with self.locks[subject_id]:
                await self.on_login(subject_id)
        elif name == "function.valves_updated" and subject_id == __id__:
            await self.update_everyone()

    # Settings

    def models(self) -> list:
        models = [model.strip() for model in re.split(r"[,\n]", self.valves.MODELS)]
        models = list(dict.fromkeys(model for model in models if model))
        if not models:
            raise ValueError("MODELS is empty")
        return models

    def base_url(self) -> str:
        if not self.valves.PROXY_URL:
            raise ValueError("PROXY_URL is not set")
        return f"https://{self.valves.PROXY_URL}/proxy/v1"

    # Events

    async def on_login(self, user_id: str):
        mode = self.valves.MODE
        slack_id = await self.save_slack_id(user_id)
        if mode == "off":
            return

        user = await Users.get_user_by_id(user_id)
        state = (user.info or {}).get("inserther") or {}
        urls, keys, configs = self.connections(user)
        index = self.find(urls)

        if index is None:
            # They got this kind of key before and deleted the connection, so leave it deleted.
            if state.get("key") == "real" or state.get("key") == mode:
                return
            needs_key = True
        else:
            needs_key = mode == "real" and bool(FAKE_KEY.match(keys[index] or "sk_test_"))

        key = None
        if needs_key:
            key = await self.real_key(slack_id) if mode == "real" else f"sk_test_{secrets.token_hex(12)}"
            if key is None:
                log.warning("User %s has no Slack ID, so no key", user_id)
                if index is None:
                    return

        await self.save(user, key, mode)

    async def update_everyone(self):
        self.models()  # stop here if the list is empty
        for listed in (await Users.get_users())["users"]:
            async with self.locks[listed.id]:
                user = await Users.get_user_by_id(listed.id)
                if user and self.find(self.connections(user)[0]) is not None:
                    try:
                        await self.save(user)
                    except Exception:
                        log.exception("Could not update the models of user %s", user.id)

    # The user's connection

    def connections(self, user) -> tuple:
        ui = (user.settings.ui if user.settings else None) or {}
        direct = ui.get("directConnections") or {}
        urls = list(direct.get("OPENAI_API_BASE_URLS") or [])
        keys = list(direct.get("OPENAI_API_KEYS") or [])
        keys += [""] * (len(urls) - len(keys))
        return urls, keys, dict(direct.get("OPENAI_API_CONFIGS") or {})

    def find(self, urls: list) -> int | None:
        url = self.base_url()
        return next((i for i, item in enumerate(urls) if item.rstrip("/") == url), None)

    async def save(self, user, key: str | None = None, mode: str | None = None):
        """Add or update our connection. Other connections stay as they are."""
        info = dict(user.info or {})
        state = dict(info.get("inserther") or {})
        urls, keys, configs = self.connections(user)
        index = self.find(urls)
        models = self.models()

        if index is None:
            index = len(urls)
            urls.append(self.base_url())
            keys.append("")
            config = {"enable": True, "connection_type": "external", "auth_type": "bearer", "prefix_id": ""}
            config["model_ids"] = models
        else:
            config = dict(configs.get(str(index)) or {})
            if "models" in state:
                config["model_ids"] = merge_models(config.get("model_ids") or [], state["models"], models)
            else:
                # First time we see this user, so set the list no matter what was in it.
                config["model_ids"] = models

        configs[str(index)] = config
        state["models"] = models
        if key:
            keys[index] = key
            state["key"] = mode

        direct = {"OPENAI_API_BASE_URLS": urls, "OPENAI_API_KEYS": keys, "OPENAI_API_CONFIGS": configs}
        await Users.update_user_settings_by_id(user.id, {"ui": {"directConnections": direct}})
        await Users.update_user_by_id(user.id, {"info": {**info, "inserther": state}})
        log.info("Updated the connection of user %s", user.id)

    # Hack Club

    async def save_slack_id(self, user_id: str) -> str | None:
        """Shown in Admin panel > Users > edit, next to the Hack Club Auth ID."""
        user = await Users.get_user_by_id(user_id)
        saved = ((user.oauth or {}).get("slack") or {}).get("sub")
        if saved:
            return saved

        sessions = [s for s in await OAuthSessions.get_sessions_by_user_id(user_id) if s.provider == "oidc"]
        if not sessions:
            return None
        token = max(sessions, key=lambda s: s.created_at).token["access_token"]

        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.get(ME_URL, headers={"Authorization": f"Bearer {token}"}) as resp:
                resp.raise_for_status()
                slack_id = ((await resp.json()).get("identity") or {}).get("slack_id")

        if slack_id:
            await Users.update_user_oauth_by_id(user_id, "slack", slack_id)
        return slack_id

    async def real_key(self, slack_id: str | None) -> str | None:
        if not slack_id:
            return None
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.post(KEYS_URL, json={"slackId": slack_id, "name": "Open HackUI"}) as resp:
                resp.raise_for_status()
                body = await resp.json()
        # TODO: check the field name once the endpoint is on for Open HackUI.
        key = body if isinstance(body, str) else body.get("key") or body.get("apiKey")
        if not isinstance(key, str) or not key:
            raise ValueError("No key in the response from ai.hackclub.com")
        return key
