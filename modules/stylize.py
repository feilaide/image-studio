"""火山方舟 Seedream 4.0 图生图客户端：调用图片生成模型对输入图做风格化重绘。

用法：from modules.stylize import stylize
     result = stylize(pil_image, "日系动漫")
     # 或
     result = stylize(pil_image, "古典油画", extra="光线更暗一些", mode="彻底")

依赖：.env 中配置 ARK_API_KEY、ARK_BASE_URL、ARK_EP_SEEDREAM。
"""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

# 优先从项目根目录的 .env 加载
load_dotenv(Path(__file__).parent.parent / ".env")

# —— 从环境变量读取，禁止硬编码 ——
ARK_API_KEY = os.getenv("ARK_API_KEY")
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
ARK_EP_SEEDREAM = os.getenv("ARK_EP_SEEDREAM")

# —— 请求参数常量 ——
TIMEOUT = 120          # 图生图比文字长，给足时间
RESPONSE_FORMAT = "b64_json"  # 直接拿 base64，避免下载 URL 的 24 小时过期问题
WATERMARK = False      # 不加水印
DEFAULT_SIZE = "2K"    # Seedream 4.0 可选值 1K/2K/4K，方式 1 用档位

# —— 风格化提示词模板（轻量 vs 彻底）——
PROMPT_TEMPLATE_LIGHT = (
    "请以输入图片为底稿，保持画面构图、主体位置、姿势与镜头不变，"
    "但必须完成完整的{style}画风转译——这不是局部微调，也不只是调色或加滤镜："
    "重建画面的造型语言、线条与笔触、材质表现、色彩体系、光影关系和空间层次，"
    "让整幅画真正成为{style}作品。"
    "保留角色身份、面部特征与核心元素，严格遵循{style}的造型规律，"
    "不要把所有风格统一成水墨或国画。"
    "{extra}"
)

PROMPT_TEMPLATE_DEEP = (
    "请以输入图片中的角色与元素为依据，做一次大胆而彻底的{style}重绘："
    "保留角色身份、面部特征、发型、服装轮廓和标志性元素，"
    "但允许改变人物的姿势、肢体动作与朝向，也可以改变镜头、构图和背景，"
    "按补充要求重新组织画面。"
    "必须改变造型语言与笔触/材质，不要只换颜色；"
    "全程遵循{style}的造型规律，不要混入其他风格。"
    "{extra}"
)


class StylizeError(Exception):
    """风格化调用异常：所有 stylize 内部的错误都用这个类抛出，消息为中文。"""


def _pil_to_data_url(img, max_side: int = 1536) -> str:
    """PIL.Image → data URL（JPEG，长边不超过 max_side，避免超限）。"""
    from PIL import Image

    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_side:
        ratio = max_side / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _download_image(url: str):
    """从 URL 下载图片，返回 PIL.Image。"""
    from PIL import Image

    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise StylizeError(f"下载生成图片失败：{e}")
    try:
        buf = io.BytesIO(resp.content)
        return Image.open(buf)
    except Exception as e:
        raise StylizeError(f"下载的图片无法解析：{e}")


def _b64_to_image(b64_str: str):
    """base64 字符串 → PIL.Image。"""
    from PIL import Image

    try:
        raw = base64.b64decode(b64_str)
        buf = io.BytesIO(raw)
        return Image.open(buf)
    except Exception as e:
        raise StylizeError(f"Base64 图片数据无法解析：{e}")


def stylize(img, style_prompt: str, extra: str = "", mode: str = "轻量",
            style_refs: list | None = None):
    """对图片执行 Seedream 图生图风格化重绘。

    参数:
        img:           PIL.Image 实例，输入图片
        style_prompt:  风格关键词，如 "日系动漫"、"古典油画"
        extra:         用户补充描述，可选
        mode:          "轻量" 或 "彻底"，控制重绘强度（靠 prompt 语义区分）
        style_refs:    风格样图（PIL.Image 或路径），最多用 2 张；打不开的跳过

    返回:
        PIL.Image，生成的结果图

    任何错误（缺环境变量、HTTP 失败、审核拦截、返回结构异常）都抛 StylizeError。
    """
    from PIL import Image as _PILImage

    # —— 前置校验 ——
    if ARK_API_KEY is None or not ARK_API_KEY.strip():
        raise StylizeError(
            "未配置 ARK_API_KEY：请在项目根目录 .env 中填写有效的火山方舟 API Key。"
        )
    if ARK_EP_SEEDREAM is None or not ARK_EP_SEEDREAM.strip():
        raise StylizeError(
            "未配置 ARK_EP_SEEDREAM：请在项目根目录 .env 中填写 Seedream 图生图的接入点 ID。"
        )
    if img is None:
        raise StylizeError("未接收到图片：请先上传图片再执行风格渲染。")
    try:
        if not isinstance(img, _PILImage.Image):
            raise StylizeError(f"输入不是 PIL.Image 实例（收到 {type(img).__name__}）。")
    except ImportError:
        pass

    # —— 风格样图：最多 2 张，坏图跳过 ——
    ref_urls: list[str] = []
    for ref in (style_refs or []):
        if len(ref_urls) >= 2:
            break
        try:
            ref_img = ref if isinstance(ref, _PILImage.Image) else _PILImage.open(ref).copy()
            ref_urls.append(_pil_to_data_url(ref_img))
        except Exception:
            continue

    # —— 组装提示词 ——
    template = PROMPT_TEMPLATE_DEEP if mode == "彻底" else PROMPT_TEMPLATE_LIGHT
    prompt = template.format(style=style_prompt, extra=extra.strip() or "")
    if ref_urls:
        prompt += (
            f"\n\n另附 {len(ref_urls)} 张同风格质感参考图，只提取其色彩方案、笔触/材质、光影与画面质感；"
            "这些图只作风格样本，不得把其中的具体人物、动物、花鸟、建筑、文字或构图照搬进结果；"
            "主体仍以输入图为准。"
        )

    # —— 构造请求体 ——
    data_url = _pil_to_data_url(img)
    payload = {
        "model": ARK_EP_SEEDREAM,
        "prompt": prompt,
        "image": [data_url] + ref_urls,             # 首张为输入图，其后为风格样图
        "size": DEFAULT_SIZE,
        "sequential_image_generation": "disabled", # 只要 1 张
        "response_format": RESPONSE_FORMAT,
        "watermark": WATERMARK,
    }
    headers = {
        "Authorization": f"Bearer {ARK_API_KEY}",
        "Content-Type": "application/json",
    }
    url = f"{ARK_BASE_URL}/images/generations"

    # —— 发送请求 ——
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT)
    except requests.Timeout:
        raise StylizeError(f"请求超时（>{TIMEOUT}s）：Seedream 图生图响应太慢，请稍后重试。")
    except requests.ConnectionError:
        raise StylizeError("网络连接失败：无法访问火山方舟 API，请检查网络或 ARK_BASE_URL。")
    except requests.RequestException as e:
        raise StylizeError(f"网络请求异常：{e}")

    # —— HTTP 状态码处理 ——
    if resp.status_code != 200:
        detail = ""
        try:
            err = resp.json()
            detail = err.get("error", {}).get("message") or err.get("message") or json.dumps(err, ensure_ascii=False)
        except Exception:
            detail = resp.text[:300]

        hints = {
            401: "API Key 无效或已过期",
            403: "没有该接入点的访问权限",
            404: "接入点 ID 不存在或 ARK_BASE_URL 错误",
            429: "请求过于频繁或免费额度已耗尽",
            500: "模型服务内部错误，请稍后重试",
            503: "模型服务暂不可用",
        }
        hint = hints.get(resp.status_code, f"HTTP {resp.status_code}")
        # 审核拦截
        if "审核" in detail or "内容安全" in detail or "blocked" in detail.lower() or "inappropriate" in detail.lower():
            raise StylizeError(f"图片或提示词未通过内容安全审核：{detail}")
        raise StylizeError(f"API 调用失败（{hint}）：{detail}")

    # —— 解析响应体 ——
    try:
        data = resp.json()
    except Exception:
        raise StylizeError("API 返回内容不是合法 JSON：" + resp.text[:200])

    # 检查顶层 error
    if "error" in data and data.get("error"):
        err = data["error"]
        msg = err.get("message") or json.dumps(err, ensure_ascii=False)
        raise StylizeError(f"API 业务错误：{msg}")

    # 提取 data 数组
    items = data.get("data")
    if not items or not isinstance(items, list) or len(items) == 0:
        raise StylizeError("API 返回 data 为空：模型未产出任何图片。原始返回：" + json.dumps(data, ensure_ascii=False)[:300])

    # 优先取第一张成功的
    first = items[0]
    if "error" in first and first.get("error"):
        msg = first["error"].get("message") or json.dumps(first["error"], ensure_ascii=False)
        raise StylizeError(f"图片生成失败：{msg}")

    # —— 解析图片 ——
    # 兼容 url 和 b64_json 两种返回
    if "b64_json" in first and first["b64_json"]:
        return _b64_to_image(first["b64_json"])
    if "url" in first and first["url"]:
        return _download_image(first["url"])

    raise StylizeError("API 返回的图片字段为空或格式未知：" + json.dumps(first, ensure_ascii=False)[:300])
