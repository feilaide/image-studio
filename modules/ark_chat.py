"""方舟 chat/completions 对话接口（纯文本，不带图）。

任何模块要调方舟对话都用这个：它只依赖 .env 的 ARK_API_KEY + ARK_BASE_URL + ARK_EP_VISION。
ARK_EP_VISION（Seed 2.1 turbo）同时支持视觉理解和纯文本对话，接入点一用到底。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import requests

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

ARK_API_KEY = os.getenv("ARK_API_KEY")
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
ARK_EP_VISION = os.getenv("ARK_EP_VISION")

REQUEST_TIMEOUT = 30


def call_ark_chat(
    system_prompt: str,
    user_prompt: str,
    *,
    extra_user_content: list[Any] | None = None,
    timeout: int = REQUEST_TIMEOUT,
) -> str | None:
    """调方舟 chat/completions。返回 content 字符串，失败返回 None（不抛异常）。

    extra_user_content 可用于多模态：传 [{"type": "image_url", "image_url": {"url": "data:..."}}] 等。
    """
    if not ARK_API_KEY or not ARK_EP_VISION:
        return None
    try:
        user_msg: Any = user_prompt
        if extra_user_content:
            user_msg = [{"type": "text", "text": user_prompt}] + extra_user_content
        payload = {
            "model": ARK_EP_VISION,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_msg},
            ],
            "thinking": {"type": "disabled"},
        }
        headers = {"Authorization": f"Bearer {ARK_API_KEY}", "Content-Type": "application/json"}
        resp = requests.post(f"{ARK_BASE_URL}/chat/completions",
                             json=payload, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            return None
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
        return str(content or "").strip()
    except Exception:
        return None


def strip_code_block(text: str) -> str:
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    return m.group(1).strip() if m else text.strip()


def extract_json(text: str) -> dict | None:
    text = strip_code_block(text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
        return None
