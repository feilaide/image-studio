"""火山方舟视觉理解客户端：调用视觉模型分析图片并返回调色参数。

用法：from modules.ark_client import analyze_image
     params = analyze_image(pil_image)  # 返回 dict，含 brightness/contrast/... 及诊断

依赖：.env 中配置 ARK_API_KEY、ARK_BASE_URL、ARK_EP_VISION；不读取 .env 时抛明确错误。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

# 优先从项目根目录的 .env 加载，其次从默认位置
load_dotenv(Path(__file__).parent.parent / ".env")

# —— 从环境变量读取，禁止硬编码 ——
ARK_API_KEY = os.getenv("ARK_API_KEY")
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
ARK_EP_VISION = os.getenv("ARK_EP_VISION")

# —— 系统提示词：要求模型只输出一个 JSON 对象 ——
SYSTEM_PROMPT = (
    "你是一名专业的图片调色师。请分析用户上传的图片，判断它在以下方面的问题，"
    "并给出修正参数。只输出一个 JSON 对象，不要输出任何解释、自然语言或 markdown 代码块标记。\n"
    "JSON 字段与取值范围严格如下：\n"
    "{\n"
    '  "brightness":    -100 到 100 之间的整数（正值提亮，负值压暗），\n'
    '  "contrast":      -100 到 100 之间的整数（正值增强反差，负值柔化），\n'
    '  "saturation":    -100 到 100 之间的整数（正值更鲜艳，负值去饱和），\n'
    '  "temperature":   -100 到 100 之间的整数（正值偏暖，负值偏冷），\n'
    '  "sharpness":       0 到 100 之间的整数（越大越锐利），\n'
    '  "vignette":        0 到 100 之间的整数（越大暗角越明显），\n'
    '  "诊断":        一句话说明图片当前的主要问题，\n'
    '  "建议滤镜":    一个简洁的风格名称（如"复古胶片""日系柔光"）\n'
    "}\n"
    "6 个参数的基准值都从 0 开始，只在确认问题后给出非零修正值。\n\n"
    "【关键约束：参数方向必须与诊断一致】\n"
    "参数是「纠正动作」，不是「问题描述」。参数方向必须反向修正诊断指出的问题：\n"
    "- 诊断偏暗、亮度不足、暗部沉黑 → brightness 必须为正值（提亮）\n"
    "- 诊断过亮、曝光过度 → brightness 必须为负值（压暗）\n"
    "- 诊断偏冷、偏蓝、色温偏低 → temperature 必须为正值（加暖纠正冷色）\n"
    "- 诊断偏暖、偏黄、色温偏高 → temperature 必须为负值（加冷纠正暖色）\n"
    "- 诊断偏灰、层次感弱、反差不足 → contrast 必须为正值（增强反差）\n"
    "- 诊断色彩平淡、饱和度不足 → saturation 必须为正值（增加鲜艳度）\n"
    "- 诊断过于花哨、颜色过浓 → saturation 必须为负值（去饱和）\n"
    "请在输出前自检：每个非零参数的方向是否与诊断文字一致，不一致则自行修正后再输出 JSON。"
)

# 用户提示（图片以外的文字补充）
USER_TEXT = "请分析这张图片的调色问题并给出修正参数。"

# HTTP 请求超时（秒）
TIMEOUT = 60


class ArkVisionError(Exception):
    """方舟视觉调用异常：所有 ark_client 内部的错误都用这个类抛出，消息为中文。"""


def _pil_to_data_url(img, max_side: int = 1536) -> str:
    """PIL.Image → data URL（JPEG，长边不超过 max_side，避免超限）。"""
    from PIL import Image

    # 统一转 RGB（处理 RGBA/灰度）并压缩长边
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_side:
        ratio = max_side / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _strip_code_block(text: str) -> str:
    """去掉模型可能包裹的 ```json ... ``` 或 ``` ... ``` 代码块。"""
    # 匹配 ```json ... ``` 或 ``` ... ```
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text.strip()


def analyze_image(img) -> dict:
    """调用方舟视觉模型分析图片，返回调色参数字典。

    返回的 dict 包含：brightness / contrast / saturation / temperature /
    sharpness / vignette / 诊断 / 建议滤镜。
    任何错误（缺环境变量、HTTP 失败、审核拦截、JSON 非法）都抛 ArkVisionError。
    """
    # —— 前置校验 ——
    if ARK_API_KEY is None or not ARK_API_KEY.strip():
        raise ArkVisionError(
            "未配置 ARK_API_KEY：请在项目根目录 .env 中填写有效的火山方舟 API Key。"
        )
    if ARK_EP_VISION is None or not ARK_EP_VISION.strip():
        raise ArkVisionError(
            "未配置 ARK_EP_VISION：请在项目根目录 .env 中填写视觉理解模型的接入点 ID。"
        )
    if img is None:
        raise ArkVisionError("未接收到图片：请先上传图片再执行 AI 自动调色。")
    # 进一步校验：必须是 PIL.Image
    try:
        from PIL import Image as _PILImage
        if not isinstance(img, _PILImage.Image):
            raise ArkVisionError(f"输入不是 PIL.Image 实例（收到 {type(img).__name__}）。")
    except ImportError:
        pass

    # —— 构造请求体 ——
    data_url = _pil_to_data_url(img)
    payload = {
        "model": ARK_EP_VISION,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": USER_TEXT},
                ],
            },
        ],
        # 关闭深度思考以节省 token；服务端若不支持该字段会忽略，不会报错
        "thinking": {"type": "disabled"},
    }
    headers = {
        "Authorization": f"Bearer {ARK_API_KEY}",
        "Content-Type": "application/json",
    }
    url = f"{ARK_BASE_URL}/chat/completions"

    # —— 发送请求 ——
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT)
    except requests.Timeout:
        raise ArkVisionError(f"请求超时（>{TIMEOUT}s）：视觉模型响应太慢，请稍后重试。")
    except requests.ConnectionError:
        raise ArkVisionError("网络连接失败：无法访问火山方舟 API，请检查网络或 ARK_BASE_URL。")
    except requests.RequestException as e:
        raise ArkVisionError(f"网络请求异常：{e}")

    # —— HTTP 状态码处理 ——
    if resp.status_code != 200:
        # 尝试从响应体提取可读的错误信息
        detail = ""
        try:
            err = resp.json()
            detail = err.get("error", {}).get("message") or err.get("message") or json.dumps(err, ensure_ascii=False)
        except Exception:
            detail = resp.text[:300]
        # 常见状态码映射到中文
        hints = {
            401: "API Key 无效或已过期",
            403: "没有该接入点的访问权限",
            404: "接入点 ID 不存在或 ARK_BASE_URL 错误",
            429: "请求过于频繁或免费额度已耗尽",
            500: "模型服务内部错误，请稍后重试",
            503: "模型服务暂不可用",
        }
        hint = hints.get(resp.status_code, f"HTTP {resp.status_code}")
        # 内容审核拦截通常返回 400/422/451 且错误消息含"审核"关键词
        if "审核" in detail or "内容安全" in detail or "blocked" in detail.lower() or "inappropriate" in detail.lower():
            raise ArkVisionError(f"图片未通过内容安全审核：{detail}")
        raise ArkVisionError(f"API 调用失败（{hint}）：{detail}")

    # —— 解析模型返回 ——
    try:
        data = resp.json()
    except Exception:
        raise ArkVisionError("API 返回内容不是合法 JSON：" + resp.text[:200])

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ArkVisionError("API 返回结构异常：缺少 choices/message/content 字段。原始返回：" + json.dumps(data, ensure_ascii=False)[:300])

    # 兼容 content 是 list（多模态文本分片）或 str
    if isinstance(content, list):
        texts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
        content = "\n".join(texts)
    content = str(content or "").strip()

    if not content:
        raise ArkVisionError("模型返回为空：未产出任何调色建议。")

    # 去掉可能包裹的代码块标记
    content = _strip_code_block(content)

    # —— 解析 JSON ——
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as e:
        # 进一步兜底：尝试提取第一个 { ... } 块
        m = re.search(r"\{[\s\S]*\}", content)
        if m:
            try:
                parsed = json.loads(m.group(0))
            except json.JSONDecodeError:
                raise ArkVisionError(f"模型返回的 JSON 无法解析：{e}\n原始内容：{content[:300]}")
        else:
            raise ArkVisionError(f"模型未返回有效 JSON：{content[:300]}")

    if not isinstance(parsed, dict):
        raise ArkVisionError(f"模型返回了非 JSON 对象：{type(parsed).__name__}")

    # —— 归一化必需字段 ——
    required = ["brightness", "contrast", "saturation", "temperature", "sharpness", "vignette"]
    for k in required:
        if k not in parsed:
            raise ArkVisionError(f"模型返回缺少字段「{k}」，无法进行调色。")

    # 把数值安全地转成 int，超出范围则截断
    def _clamp(name: str, lo: int, hi: int) -> int:
        v = parsed.get(name, 0)
        try:
            v = int(float(v))
        except (TypeError, ValueError):
            return 0
        return max(lo, min(hi, v))

    parsed["brightness"] = _clamp("brightness", -100, 100)
    parsed["contrast"] = _clamp("contrast", -100, 100)
    parsed["saturation"] = _clamp("saturation", -100, 100)
    parsed["temperature"] = _clamp("temperature", -100, 100)
    parsed["sharpness"] = _clamp("sharpness", 0, 100)
    parsed["vignette"] = _clamp("vignette", 0, 100)

    # 诊断 / 建议滤镜 可选字段
    parsed.setdefault("诊断", "模型未给出诊断")
    parsed.setdefault("建议滤镜", "未指定")

    return parsed
