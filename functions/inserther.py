"""
title: Inserther
author: Open HackUI
description: Gives every user their own Hack Club AI key at login, and keeps the model list up to date.
version: 3.0.1
"""

import asyncio
import logging
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

import aiohttp
from pydantic import BaseModel, Field

from open_webui.models.config import Config
from open_webui.models.models import ModelForm, Models
from open_webui.models.oauth_sessions import OAuthSessions
from open_webui.models.users import Users

log = logging.getLogger(__name__)

ME_URL = "https://auth.hackclub.com/api/v1/me"
KEYS_URL = "https://ai.hackclub.com/internal/keys"
BASE_URL = "https://ai.hackclub.com/proxy/v1"
TIMEOUT = aiohttp.ClientTimeout(total=15)
DAY = 24 * 60 * 60

# Each user's key is a user variable, which the shared connection puts in its Authorization header.
KEY_VARIABLE = "hackclub_ai_key"
CONNECTION = {
    "enable": True,
    "connection_type": "external",
    "auth_type": "none",
    "headers": {"Authorization": "Bearer {{user.variables.%s}}" % KEY_VARIABLE},
}

# Keys from Test mode, and the ones the old Inserther service made up.
FAKE_KEY = re.compile(r"sk_(test_|\d\d:\d\d:\d\d_)")

ICON_URL = "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-avatar@2.12.0/avatars/%s.webp"
# First part of the model ID: icon name. The rest gets the default icon.
ICONS = {
    "aion-labs": "aionlabs",
    "amazon": "nova",
    "anthropic": "claude",
    "baidu": "wenxin",
    "bytedance": "bytedance",
    "bytedance-seed": "doubao",
    "cohere": "cohere",
    "deepseek": "deepseek",
    "fireworks": "fireworks",
    "google": "google",
    "ibm-granite": "ibm",
    "inclusionai": "ling",
    "inference-net": "inference",
    "liquid": "liquid",
    "meta": "meta",
    "meta-llama": "meta",
    "microsoft": "microsoft",
    "minimax": "minimax",
    "mistralai": "mistral",
    "moonshotai": "moonshot",
    "morph": "morph",
    "nvidia": "nvidia",
    "openai": "openai",
    "openrouter": "openrouter",
    "perceptron": "perceptron",
    "perplexity": "perplexity",
    "qwen": "qwen",
    "reflection": "reflection",
    "rekaai": "reka",
    "relace": "relace",
    "sakana": "sakana",
    "stepfun": "stepfun",
    "tencent": "hunyuan",
    "upstage": "upstage",
    "x-ai": "grok",
    "xiaomi": "xiaomimimo",
    "z-ai": "zai",
}


class Event:
    class Valves(BaseModel):
        MODE: Literal["off", "test", "real"] = Field(
            default="off",
            description="off: only save Slack IDs. test: give users a fake key. "
            "real: get a key from ai.hackclub.com, also for users who still have a fake one.",
        )
        MAX_PRICE: float = Field(
            default=1,
            ge=0,
            description="Only show models that cost at most this many dollars per million output tokens.",
        )
        EXCLUDE: str = Field(
            default="cognitivecomputations/, gryphe/, sao10k/, thedrummer/",
            description="Hide models whose ID starts with one of these, separated by commas. "
            "The default hides uncensored and roleplay models.",
        )

    def __init__(self):
        self.valves = self.Valves()
        self.user_locks = defaultdict(asyncio.Lock)
        self.models_lock = asyncio.Lock()
        self.refreshed_at = 0

    async def event(self, event: dict, __id__: str):
        name = event.get("event")
        subject_id = (event.get("subject") or {}).get("id")

        if name == "auth.logged_in" and subject_id:
            try:
                async with self.user_locks[subject_id]:
                    await self.on_login(subject_id)
            finally:
                # Functions have no timer, so the first login after a day refreshes the models.
                await self.refresh_models()
        elif name in ("function.enabled", "function.valves_updated") and subject_id == __id__:
            await self.refresh_models(force=True)

    # Users

    async def on_login(self, user_id: str):
        mode = self.valves.MODE
        slack_id = await self.save_slack_id(user_id)
        if mode == "off":
            return

        user = await Users.get_user_by_id(user_id)
        key = user.variables.get(KEY_VARIABLE)
        if key and not (mode == "real" and FAKE_KEY.match(key)):
            return

        if mode == "real":
            if not slack_id:
                log.warning("User %s has no Slack ID, so no key", user_id)
                return
            key = await self.real_key(slack_id)
        else:
            now = datetime.now(ZoneInfo("Europe/Amsterdam"))
            key = f"sk_test_{now:%H:%M:%S}_{secrets.token_hex(12)}"

        await Users.update_user_by_id(user_id, {"variables": {**user.variables, KEY_VARIABLE: key}})
        log.info("Saved a %s key for user %s", mode, user_id)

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

    async def real_key(self, slack_id: str) -> str:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.post(KEYS_URL, json={"slackId": slack_id, "name": "Open HackUI"}) as resp:
                resp.raise_for_status()
                body = await resp.json()
        # TODO: check the field name once the endpoint is on for Open HackUI.
        key = body if isinstance(body, str) else body.get("key") or body.get("apiKey")
        if not isinstance(key, str) or not key:
            raise ValueError("No key in the response from ai.hackclub.com")
        return key

    # Models

    async def refresh_models(self, force: bool = False):
        if self.valves.MODE == "off":
            return
        async with self.models_lock:
            if not force and time.time() - self.refreshed_at < DAY:
                return
            names = await self.fetch_models()
            await self.save_models(names)
            await self.save_connection(list(names))
            self.refreshed_at = time.time()
            log.info("Refreshed the model list, %d models", len(names))

    async def fetch_models(self) -> dict:
        """The models to show, as {id: name}. Raises if there are none, so the old list stays."""
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.get(f"{BASE_URL}/models") as resp:
                resp.raise_for_status()
                models = (await resp.json())["data"]

        exclude = tuple(item.strip() for item in self.valves.EXCLUDE.split(",") if item.strip())
        names = {}
        for model in models:
            model_id = model["id"]
            # "~" is an alias of another model, and these endings are other versions of the same model.
            if model_id.startswith("~") or model_id.endswith((":batch", ":tee")) or model_id.startswith(exclude):
                continue
            if (model.get("architecture") or {}).get("output_modalities") != ["text"]:
                continue
            # Open WebUI sends tools with every chat, and models that can't use them reject that.
            if "tools" not in (model.get("supported_parameters") or []):
                continue
            try:
                price = float(model["pricing"]["completion"]) * 1_000_000
            except (KeyError, TypeError, ValueError):
                continue
            # Routers have a price of -1, because it depends on the model they pick.
            if 0 <= price <= self.valves.MAX_PRICE:
                # "Qwen: Qwen3.8 Flash" becomes "Qwen3.8 Flash"
                names[model_id] = " ".join((model.get("name") or model_id).split(": ", 1)[-1].split())

        if not names:
            raise ValueError("No models left to show")
        return names

    async def save_models(self, names: dict):
        """Gives models a name and an icon, and shows them to everyone. Only touches models it added itself."""
        existing = {model.id: model for model in await Models.get_all_models()}
        owner = await Users.get_first_user()

        for model_id, name in names.items():
            if model_id in existing:
                continue
            icon = ICONS.get(model_id.split("/")[0])
            meta = {"inserther": True}
            if icon:
                meta["profile_image_url"] = ICON_URL % icon
            await Models.insert_new_model(
                ModelForm(
                    id=model_id,
                    name=name,
                    meta=meta,
                    params={},
                    access_grants=[{"principal_type": "user", "principal_id": "*", "permission": "read"}],
                ),
                owner.id,
            )

        for model_id, model in existing.items():
            if model_id not in names and model.meta.model_dump().get("inserther"):
                await Models.delete_model_by_id(model_id)

    async def save_connection(self, model_ids: list):
        """Adds the shared connection, or updates its models. Other connections stay as they are."""
        values = await Config.get_many("openai.api_base_urls", "openai.api_keys", "openai.api_configs")
        urls = list(values.get("openai.api_base_urls") or [])
        keys = list(values.get("openai.api_keys") or [])
        keys += [""] * (len(urls) - len(keys))
        configs = dict(values.get("openai.api_configs") or {})
        updates = {}

        if BASE_URL in urls:
            index = urls.index(BASE_URL)
            config = configs.get(str(index)) or CONNECTION
        else:
            if urls == ["https://api.openai.com/v1"] and not keys[0]:
                # Open WebUI's default connection, which does nothing without a key.
                urls, keys, configs = [], [], {}
            index = len(urls)
            urls.append(BASE_URL)
            keys.append("")
            config = CONNECTION
            updates["openai.enable"] = True

        configs[str(index)] = {**config, "model_ids": model_ids}
        updates |= {"openai.api_base_urls": urls, "openai.api_keys": keys, "openai.api_configs": configs}
        await Config.upsert(updates)
