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
# 对话/规划专用 key（可与生图 key 不同账号或不同权限；没配就复用 ARK_API_KEY）
ARK_CHAT_API_KEY = os.getenv("ARK_CHAT_API_KEY")
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
ARK_EP_VISION = os.getenv("ARK_EP_VISION")
# 可选：配了就用「思考模型」做对话/规划（thinking: enabled）；没配退回 ARK_EP_VISION
ARK_EP_CHAT_THINK = os.getenv("ARK_EP_CHAT_THINK")

REQUEST_TIMEOUT = 30
THINK_TIMEOUT = 90     # 带思考的模型慢，单独给足时间


def call_ark_chat(
    system_prompt: str,
    user_prompt: str,
    *,
    extra_user_content: list[Any] | None = None,
    timeout: int = REQUEST_TIMEOUT,
    think: bool = False,
) -> str | None:
    """调方舟 chat/completions。返回 content 字符串，失败返回 None（不抛异常）。

    extra_user_content 可用于多模态：传 [{"type": "image_url", "image_url": {"url": "data:..."}}] 等。
    - 配了 ARK_EP_CHAT_THINK（对话模型）就默认走它，不再用 VISION；
    - think=True 才开思考（慢但推理强），默认关（实测 2 秒内）；
    - 没配对话模型时退回 ARK_EP_VISION，行为与旧版一致。
    """
    if not ARK_API_KEY or not ARK_EP_VISION:
        return None
    use_chat = bool(ARK_EP_CHAT_THINK)
    use_think = bool(think and use_chat)
    if use_chat:
        key = ARK_CHAT_API_KEY or ARK_API_KEY
        if use_think:
            timeout = max(timeout, THINK_TIMEOUT)
    else:
        key = ARK_API_KEY
    try:
        user_msg: Any = user_prompt
        if extra_user_content:
            user_msg = [{"type": "text", "text": user_prompt}] + extra_user_content
        payload = {
            "model": ARK_EP_CHAT_THINK if use_chat else ARK_EP_VISION,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_msg},
            ],
            "thinking": {"type": "enabled" if use_think else "disabled"},
        }
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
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
