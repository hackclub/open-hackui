"""
title: Inserther
author: Open HackUI
description: Gives every new user a direct connection to ai.hackclub.com, with a key from Inserther.
version: 1.0.0
"""

import logging
import os

import aiohttp
from pydantic import BaseModel, Field

from open_webui.models.users import Users

log = logging.getLogger(__name__)


class Event:
    class Valves(BaseModel):
        INSERTHER_URL: str = Field(
            default=os.getenv("INSERTHER_URL", "http://hackui-inserther:1826"),
            description="Internal URL of Inserther",
        )
        PROXY_URL: str = Field(
            default=os.getenv("PROXY_URL", ""),
            description="Host of the CORS proxy, without https://",
        )

    def __init__(self):
        self.valves = self.Valves()

    async def event(self, event: dict):
        if event.get("event") != "user.created":
            return

        user_id = (event.get("subject") or {}).get("id")
        if not user_id:
            return
        if not self.valves.PROXY_URL:
            raise ValueError("PROXY_URL is not set")

        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{self.valves.INSERTHER_URL}/api/key") as resp:
                resp.raise_for_status()
                api_key = (await resp.json())["apiKey"]

        # This runs inside Open WebUI, so it needs no token and also works for pending users.
        user = await Users.update_user_settings_by_id(
            user_id,
            {
                "ui": {
                    "directConnections": {
                        "OPENAI_API_BASE_URLS": [f"https://{self.valves.PROXY_URL}/proxy/v1"],
                        "OPENAI_API_KEYS": [api_key],
                        "OPENAI_API_CONFIGS": {
                            "0": {
                                "enable": True,
                                "connection_type": "external",
                                "auth_type": "bearer",
                                "prefix_id": "",
                                "model_ids": ["xiaomi/mimo-v2.5", "qwen/qwen3.6-flash", ""],
                            }
                        },
                    }
                }
            },
        )
        if user is None:
            raise ValueError(f"User {user_id} not found")
        log.info("Inserted connection for user %s", user_id)
