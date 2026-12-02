"""多模型生图适配层。

统一入口 generate_image(provider, prompt, refs, size, negative) 分发到三家 provider：
- seedream：火山方舟 Seedream（现有，多参考图强）
- qwen：阿里云百炼 qwen-image（原生 multimodal，免费额度）
- zimage：硅基流动 Z-Image（OpenAI 兼容，文生图为主、抗 AI 脸）

所有模型 ID / Key / base_url 走环境变量，无硬编码；错误统一用 ImageProviderError（中文）。
"""
from __future__ import annotations

import base64
import io
import os
from dataclasses import dataclass
from typing import Any

import requests
from PIL import Image

from modules.meme import _b64_to_image, _pil_to_data_url
from modules.retry import RetryExhausted, post_with_retry


# ----------------------------------------------------------
# 异常
# ----------------------------------------------------------

class ImageProviderError(Exception):
    """多模型适配层统一异常。消息为中文。"""


# ----------------------------------------------------------
# 能力声明
# ----------------------------------------------------------

@dataclass(frozen=True)
class ProviderSpec:
    name: str                 # seedream | qwen | zimage
    key_env: str              # 读取哪个环境变量作为 api key
    base_url_env: str         # 基础地址环境变量
    model_env: str            # 模型 ID 环境变量
    size_param: str           # 请求体里尺寸字段名：size 或 image_size 或 parameters.size
    supports_multi_ref: bool  # 是否支持多参考图
    accepts_size_tier: bool   # 是否接受 2K 这种档位（否则要转像素）
    url_download: bool        # 返回图需要从 URL 下载（False 时直收 b64_json）
    max_refs: int = 14        # 单次请求最多接受的参考图张数


PROVIDERS: dict[str, ProviderSpec] = {
    "seedream": ProviderSpec(
        name="seedream",
        key_env="ARK_API_KEY",
        base_url_env="ARK_BASE_URL",
        model_env="ARK_EP_SEEDREAM",
        size_param="size",
        supports_multi_ref=True,
        accepts_size_tier=True,
        url_download=False,
        max_refs=14,
    ),
    "qwen": ProviderSpec(
        name="qwen",
        key_env="DASHSCOPE_API_KEY",
        base_url_env="QWEN_BASE_URL",
        model_env="QWEN_IMAGE_MODEL",
        size_param="parameters.size",
        supports_multi_ref=True,
        accepts_size_tier=False,
        url_download=True,
        max_refs=3,
    ),
    "zimage": ProviderSpec(
        name="zimage",
        key_env="SILICONFLOW_API_KEY",
        base_url_env="ZIMAGE_BASE_URL",
        model_env="ZIMAGE_MODEL",
        size_param="image_size",
        supports_multi_ref=False,
        accepts_size_tier=False,
        url_download=True,
        max_refs=0,
    ),
}

# 档位 → 像素映射表（不接受档位的 provider 用）
_TIER_TO_PX: dict[str, tuple[int, int]] = {
    "1K": (1024, 1024),
    "2K": (2048, 2048),
    "4K": (4096, 4096),
}

# 各平台尺寸范围（保守，以实测为准）
_SEEDREAM_RATIO = (1 / 16, 16)
_SEEDREAM_PIXELS = (921600, 16777216)
_QWEN_RATIO = (1 / 16, 16)
_ZIMAGE_RATIO = (1 / 16, 16)


# ----------------------------------------------------------
# 尺寸归一化
# ----------------------------------------------------------

def _normalize_size(size: str, spec: ProviderSpec) -> str:
    """把统一入口的 size 转成 provider 需要的格式。

    - 若 provider 接受档位（seedream）：原样返回（大小写归一化）
    - 否则：档位 → 像素（宽x高）；宽x高 原样保留；校验范围
    """
    if not isinstance(size, str) or not size.strip():
        raise ImageProviderError("size 不能为空")

    s = size.strip()
    upper = s.upper()

    # 档位 → provider 接受档位：直接返回大写
    if spec.accepts_size_tier and upper in ("1K", "2K", "4K"):
        return upper

    # 档位 → provider 不接受档位：转像素
    if upper in _TIER_TO_PX:
        w, h = _TIER_TO_PX[upper]
    else:
        # 宽x高
        parts = upper.replace("X", "x").split("x")
        if len(parts) != 2:
            raise ImageProviderError(
                f"非法 size：{size}（应为 1K/2K/4K 或 宽x高，如 3136x1344）"
            )
        try:
            w, h = int(parts[0]), int(parts[1])
        except ValueError:
            raise ImageProviderError(f"非法 size：{size}，宽高必须是整数")
        if w <= 0 or h <= 0:
            raise ImageProviderError(f"非法 size：{size}，宽高必须为正整数")

    ratio = w / h
    lo, hi = _SEEDREAM_RATIO
    if not (lo <= ratio <= hi):
        raise ImageProviderError(f"非法 size：{size}，宽高比超出 [{lo}, {hi}]")
    lo_px, hi_px = _SEEDREAM_PIXELS
    if not (lo_px <= w * h <= hi_px):
        raise ImageProviderError(f"非法 size：{size}，总像素超出允许范围")

    # 分隔符：qwen 要求 * 而非 x；长边不超过 2048（超出按比例钳制）
    if spec.name == "qwen":
        if max(w, h) > 2048:
            if w >= h:
                h = max(1, int(h * 2048 / w))
                w = 2048
            else:
                w = max(1, int(w * 2048 / h))
                h = 2048
        return f"{w}*{h}"
    return f"{w}x{h}"


# ----------------------------------------------------------
# 请求构造
# ----------------------------------------------------------

def _build_payload(provider: str, prompt: str, refs: list[Image.Image] | None,
                   size: str, negative: str, spec: ProviderSpec) -> tuple[dict, dict, str]:
    """返回 (payload, headers, endpoint)。"""
    api_key = os.getenv(spec.key_env, "")
    base_url = os.getenv(spec.base_url_env, "")
    model = os.getenv(spec.model_env, "")
    if not api_key:
        raise ImageProviderError(f"未配置 {spec.key_env}")
    if not base_url:
        raise ImageProviderError(f"未配置 {spec.base_url_env}")
    if not model:
        raise ImageProviderError(f"未配置 {spec.model_env}")

    size_norm = _normalize_size(size, spec)
    refs = refs or []

    # zimage 不支持多参考图
    if refs and not spec.supports_multi_ref:
        raise ImageProviderError(
            "zimage 当前仅支持文生图，多参考请用 seedream/qwen"
        )

    # —— seedream ——
    if provider == "seedream":
        endpoint = f"{base_url.rstrip('/')}/images/generations"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "size": size_norm,
            "sequential_image_generation": "disabled",
            "response_format": "b64_json",
            "watermark": False,
        }
        if refs:
            payload["image"] = [_pil_to_data_url(img) for img in refs[:spec.max_refs]]
        return payload, headers, endpoint

    # —— qwen（百炼原生 multimodal 端点）——
    if provider == "qwen":
        endpoint = (
            f"{base_url.rstrip('/')}/api/v1/services/aigc/"
            f"multimodal-generation/generation"
        )
        headers = {"Authorization": f"Bearer {api_key}"}
        content: list[dict[str, Any]] = [{"text": prompt}]
        for img in refs[:spec.max_refs]:  # 上限由 spec 声明（qwen 3 张）
            content.append({"image": _pil_to_data_url(img)})
        payload = {
            "model": model,
            "input": {
                "messages": [
                    {"role": "user", "content": content},
                ],
            },
            "parameters": {
                "size": size_norm,
                "n": 1,
                "watermark": False,
                "negative_prompt": negative or "",
            },
        }
        return payload, headers, endpoint

    # —— zimage（OpenAI 兼容）——
    if provider == "zimage":
        endpoint = f"{base_url.rstrip('/')}/images/generations"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload = {
            "model": model,
            "prompt": prompt,
            "image_size": size_norm,
            "negative_prompt": negative or "",
        }
        return payload, headers, endpoint

    raise ImageProviderError(f"未知 provider：{provider}，可选：{list(PROVIDERS.keys())}")


# ----------------------------------------------------------
# 错误处理
# ----------------------------------------------------------

_BLOCKED_KEYWORDS = ("审核", "内容安全", "blocked", "block", "违规", "敏感")


def _translate_http_error(status: int, body: str) -> str:
    """HTTP 错误码 → 中文提示。"""
    body_lower = body.lower() if body else ""
    if any(k.lower() in body_lower for k in _BLOCKED_KEYWORDS):
        return f"内容审核拦截，换个描述试试（HTTP {status}）"
    if status == 401:
        return f"API Key 无效或已过期（HTTP 401）"
    if status == 403:
        return f"无权限访问该资源（HTTP 403）"
    if status == 404:
        return f"模型 ID 或接口地址错误（HTTP 404）"
    if status == 429:
        return f"请求限流或额度耗尽（HTTP 429）"
    if status in (500, 502, 503):
        return f"服务端临时异常（HTTP {status}），稍后重试"
    return f"生图请求失败（HTTP {status}）"


# ----------------------------------------------------------
# 统一入口
# ----------------------------------------------------------

def generate_image(
    provider: str,
    prompt: str,
    refs: list[Image.Image] | None = None,
    size: str = "2K",
    negative: str = "",
) -> Image.Image:
    """统一生图入口。返回 PIL.Image。

    参数:
        provider: seedream | qwen | zimage
        prompt:   已组装好的中文画面提示词
        refs:     PIL.Image 参考图列表（多参考；zimage 不支持）
        size:     "1K/2K/4K" 或 "宽x高" 像素值
        negative: 负面提示词（支持的 provider 才传）

    错误:
        ImageProviderError（中文消息，绝不打印完整 API Key）
    """
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise ImageProviderError(
            f"未知 provider：{provider}，可选：{list(PROVIDERS.keys())}"
        )
    if not prompt or not prompt.strip():
        raise ImageProviderError("prompt 为空，请至少填写场景或梗元素")

    spec = PROVIDERS[provider]
    payload, headers, endpoint = _build_payload(provider, prompt, refs, size, negative, spec)

    try:
        resp = post_with_retry(
            endpoint, json=payload, headers=headers, timeout=120, attempts=3,
            retry_on_timeout=False,  # 生图按张计费，超时无法确认是否已出图
        )
    except RetryExhausted as e:
        if isinstance(e.last_error, requests.Timeout):
            raise ImageProviderError(
                f"生图请求超时（120s）：服务端可能已生成，请先到控制台确认额度，"
                f"不要立即重复提交。provider={provider}"
            ) from e
        raise ImageProviderError(
            f"生图请求连续失败（已尝试 {e.attempts} 次）：{e.last_error}。"
            f"provider={provider}，请检查网络后重试。"
        ) from e

    if resp.status_code != 200:
        try:
            body_text = resp.text[:400]
        except Exception:
            body_text = ""
        raise ImageProviderError(_translate_http_error(resp.status_code, body_text))

    # 解析响应
    try:
        data = resp.json()
    except Exception:
        raise ImageProviderError(f"响应 JSON 解析失败，provider={provider}")

    return _parse_response(provider, data, spec)


def _parse_response(provider: str, data: dict, spec: ProviderSpec) -> Image.Image:
    """按 provider 的真实响应结构取图。"""
    # seedream：b64_json 直转 / url 下载
    if provider == "seedream":
        items = data.get("data") or []
        if not items:
            raise ImageProviderError("Seedream 响应 data 为空")
        item = items[0]
        if item.get("b64_json"):
            return _b64_to_image(item["b64_json"])
        if item.get("url"):
            return _download_url(item["url"])
        raise ImageProviderError("Seedream 响应未包含 b64_json 或 url")

    # qwen：output.choices[0].message.content[0].image → URL 下载
    if provider == "qwen":
        output = data.get("output") or {}
        choices = output.get("choices") or []
        if not choices:
            raise ImageProviderError("qwen 响应 choices 为空")
        message = choices[0].get("message") or {}
        content = message.get("content") or []
        if not content or not isinstance(content[0], dict):
            raise ImageProviderError("qwen 响应 content 结构异常")
        image_url = content[0].get("image")
        if not image_url:
            raise ImageProviderError("qwen 响应未包含 image URL")
        return _download_url(image_url)

    # zimage：data[0].url 下载
    if provider == "zimage":
        items = data.get("data") or []
        if not items:
            raise ImageProviderError("zimage 响应 data 为空")
        url = items[0].get("url")
        if not url:
            raise ImageProviderError("zimage 响应未包含 url")
        return _download_url(url)

    raise ImageProviderError(f"未知 provider：{provider}")


def _download_url(url: str) -> Image.Image:
    """下载图片 URL → PIL.Image。"""
    try:
        resp = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code != 200:
            raise ImageProviderError(f"图片下载失败，HTTP {resp.status_code}")
        return Image.open(io.BytesIO(resp.content))
    except ImageProviderError:
        raise
    except requests.Timeout:
        raise ImageProviderError("图片下载超时")
    except requests.ConnectionError:
        raise ImageProviderError("图片下载网络异常")
    except Exception as e:
        raise ImageProviderError(f"图片下载解析失败：{e}")
