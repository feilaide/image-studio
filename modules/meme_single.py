"""单张梗元素集合图：主角 + 复杂背景 + 多个梗元素，一次生成一张信息量大的图。

用法：
    from modules.meme_single import build_meme_prompt, generate_single

prompt 组装：把主角、场景、梗元素清单、风格、补充描述整合成一段详细中文 prompt。
生图：以主角定妆图为 image 数组首位，复用 modules.meme.py 的 Seedream 请求结构。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from modules.meme import (
    CHAR_DIR,
    MemeError,
    load_character,
    load_character_file_exists,
    list_characters,
    _pil_to_data_url,
    _b64_to_image,
)

# —— prompt 组装 ——

def build_meme_prompt(
    role: str = "",
    scene: str = "",
    elements: str = "",
    style: str = "写实动漫风",
    extra: str = "",
    title: str = "",
) -> str:
    """把各字段组装成一段详细、有画面感的中文 prompt。

    参数:
        role:     主角角色名（如「BLG 上单 Bin」）
        scene:    场景/背景（如「BLG 训练室，元素复杂」）
        elements: 梗元素清单（每行一个，如「主角抱着大飞鼠玩偶」）
        style:    画面风格（如「写实动漫风」「3D 皮克斯」）
        extra:    自由补充描述
        title:    可选画面标题文字（prompt 里会引导模型把标题画进图里）

    返回:
        一段可直接送入 Seedream 的中文 prompt
    """
    # 处理梗元素清单：支持多行或逗号分隔
    elem_lines: list[str] = []
    if elements:
        for line in elements.replace(",", "\n").split("\n"):
            item = line.strip().strip("-").strip("•").strip()
            if item:
                elem_lines.append(item)

    # —— 组装主体段 ——
    role_part = f"主角是「{role}」，" if role else ""
    scene_part = f"场景是「{scene}」，" if scene else ""
    style_part = f"整体画面风格为「{style}」，" if style else ""
    title_part = f"在画面醒目位置加上书法体标题文字「{title}」，" if title else ""
    extra_part = f"其他补充要求：{extra}。" if extra else ""

    # —— 元素分布描述 ——
    elem_desc = ""
    if elem_lines:
        elem_desc = "画面中需要包含以下梗元素（每个元素都要清晰可辨、位置合理）："
        for i, item in enumerate(elem_lines, 1):
            elem_desc += f"\n{i}. {item}"
        elem_desc += "\n请让这些元素自然地融入场景中，不要生硬堆砌。"

    prompt = (
        f"{role_part}{scene_part}{style_part}{title_part}"
        f"构图饱满、画面信息量大、元素丰富、细节清晰，"
        f"让观看者一眼扫过去能发现多个梗。"
        f"{elem_desc}"
        f"{extra_part}"
        "保持主角的脸型、发型、衣着与参考图定妆照一致，"
        "角色形象准确不偏离，其他梗元素和场景可以大胆发挥创意。"
    )
    return prompt


# —— 单张生图 ——

def _validate_size(size: str) -> str:
    """校验 size：允许 1K/2K/4K（大小写不敏感）或「宽x高」像素值。非法抛 MemeError。"""
    s = str(size).strip()
    if not s:
        raise MemeError("size 不能为空")
    upper = s.upper()
    if upper in ("1K", "2K", "4K"):
        return upper
    # 像素值：宽x高，分隔符支持 x / X
    parts = upper.replace("X", "x").split("x")
    if len(parts) != 2:
        raise MemeError(f"非法 size：{size}（应为 1K/2K/4K 或 宽x高，如 3136x1344）")
    try:
        w, h = int(parts[0]), int(parts[1])
    except ValueError:
        raise MemeError(f"非法 size：{size}，宽高必须是整数")
    if w <= 0 or h <= 0:
        raise MemeError(f"非法 size：{size}，宽高必须为正整数")
    ratio = w / h
    if not (1 / 16 <= ratio <= 16):
        raise MemeError(f"非法 size：{size}，宽高比超出 [1/16, 16]")
    if not (921600 <= w * h <= 16777216):
        raise MemeError(f"非法 size：{size}，总像素超出 Seedream 4.0 允许范围")
    return f"{w}x{h}"


def generate_single(
    role_img: Image.Image | None,
    prompt: str,
    extra_refs: list[Image.Image] | None = None,
    size: str = "2K",
) -> Image.Image:
    """以主角定妆图为参考（image 数组首位），加上可选多张灵感参考图。

    参数:
        role_img:   主角定妆 PIL.Image（可为 None，但建议有）
        prompt:     已组装好的中文 prompt
        extra_refs: 可选灵感参考图列表（最多 13 张，角色图+灵感图合计 ≤ 14）
        size:       画布尺寸，默认 "2K"（与旧行为一致）；
                    支持 "1K" / "2K" / "4K"（大小写不敏感）或 "宽x高" 像素值，
                    宽高比范围 [1/16, 16]，总像素 [921600, 16777216]

    返回:
        PIL.Image，单张结果图

    错误:
        MemeError（中文消息）
    """
    import io, json, os
    import requests

    api_key = os.getenv("ARK_API_KEY")
    base_url = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
    ep = os.getenv("ARK_EP_SEEDREAM")

    if not api_key:
        raise MemeError("未配置 ARK_API_KEY")
    if not ep:
        raise MemeError("未配置 ARK_EP_SEEDREAM")
    if not prompt.strip():
        raise MemeError("prompt 为空，请至少填写场景或梗元素")

    # 校验 size（新增：默认值与旧行为完全一致）
    size = _validate_size(size)

    # 参考图列表：角色图（如果有）+ 灵感参考图，Seedream 最多 14 张
    refs: list[str] = []
    if role_img is not None:
        refs.append(_pil_to_data_url(role_img))
    if extra_refs:
        for img in extra_refs[: 14 - len(refs)]:
            if isinstance(img, Image.Image):
                refs.append(_pil_to_data_url(img))

    payload: dict = {
        "model": ep,
        "prompt": prompt,
        "size": size,
        "sequential_image_generation": "disabled",
        "response_format": "b64_json",
        "watermark": False,
    }
    if refs:
        payload["image"] = refs
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    url = f"{base_url}/images/generations"
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=120)
    except requests.Timeout:
        raise MemeError("梗图生成超时（>120s）")
    except requests.ConnectionError:
        raise MemeError("网络连接失败，无法访问火山方舟 API")
    except requests.RequestException as e:
        raise MemeError(f"网络请求异常：{e}")

    if resp.status_code != 200:
        detail = ""
        try:
            err = resp.json()
            detail = err.get("error", {}).get("message") or err.get("message", "")
        except Exception:
            detail = resp.text[:300]
        if "审核" in detail or "内容安全" in detail or "blocked" in detail.lower():
            raise MemeError(f"梗图未通过内容安全审核：{detail}")
        raise MemeError(f"API 调用失败（HTTP {resp.status_code}）：{detail}")

    try:
        data = resp.json()
    except Exception:
        raise MemeError("API 返回非合法 JSON")

    if "error" in data and data["error"]:
        msg = data["error"].get("message") or json.dumps(data["error"], ensure_ascii=False)
        raise MemeError(f"API 业务错误：{msg}")

    items = data.get("data")
    if not items:
        raise MemeError("API 返回 data 为空：模型未产出图片")

    first = items[0]
    if "b64_json" in first and first["b64_json"]:
        return _b64_to_image(first["b64_json"])
    if "url" in first and first["url"]:
        try:
            img_resp = requests.get(first["url"], timeout=30)
            img_resp.raise_for_status()
            return Image.open(io.BytesIO(img_resp.content))
        except Exception as e:
            raise MemeError(f"下载生成图片失败：{e}")

    raise MemeError("API 返回图片字段为空或格式未知")


# —— 便捷封装：从角色名直接生图 ——

def make_meme(
    role_name: str = "",
    scene: str = "",
    elements: str = "",
    style: str = "写实动漫风",
    title: str = "",
    extra: str = "",
) -> Image.Image:
    """一站式：角色名 → 加载定妆图 → 组装 prompt → 生图。

    预检：角色名必须在 characters/ 目录有定妆图，否则 MemeError。
    """
    if not role_name or not role_name.strip():
        raise MemeError("请先选择主角角色")
    if not load_character_file_exists(role_name):
        raise MemeError(f"角色「{role_name}」未注册：请先在①角色管理上传定妆图")

    role_img = load_character(role_name)
    prompt = build_meme_prompt(
        role=role_name, scene=scene, elements=elements,
        style=style, title=title, extra=extra,
    )
    return generate_single(role_img, prompt)
