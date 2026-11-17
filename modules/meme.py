"""梗图工坊：角色管理 + Seedream 4.0 多图分镜生图 + Pillow 本地编排。

用法：
    from modules.meme import list_characters, load_character, generate_panel, generate_comic

依赖：.env 中配置 ARK_API_KEY 和 ARK_EP_SEEDREAM（与风格渲染共用同一个接入点）。
Seedream 4.0 支持多图参考（2-14 张）：角色定妆图 + 可选场景参考图 → 单张结果图。
"""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path

from PIL import Image

# —— 常量 ——
CHAR_DIR = Path(__file__).parent.parent / "characters"
SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".webp"}


class MemeError(Exception):
    """梗图工坊统一异常，消息为中文。"""


# —— 角色管理 ——

def list_characters() -> list[str]:
    """扫描 characters/ 目录，返回所有角色名（文件名不含扩展名）。"""
    if not CHAR_DIR.exists():
        return []
    names = []
    for f in CHAR_DIR.iterdir():
        if f.suffix.lower() in SUPPORTED_EXT:
            names.append(f.stem)
    return sorted(names)


def load_character(name: str) -> Image.Image:
    """根据角色名加载 PIL.Image。找不到时抛 MemeError。"""
    if not CHAR_DIR.exists():
        raise MemeError(f"角色目录不存在：{CHAR_DIR}")
    for f in CHAR_DIR.iterdir():
        if f.stem == name and f.suffix.lower() in SUPPORTED_EXT:
            try:
                return Image.open(f)
            except Exception as e:
                raise MemeError(f"角色图「{name}」无法解析：{e}")
    raise MemeError(f"未找到角色「{name}」：请先在 characters/ 目录放入定妆图")


def save_character(img: Image.Image, name: str) -> Path:
    """保存角色定妆图到 characters/，返回保存路径。"""
    CHAR_DIR.mkdir(exist_ok=True)
    # 清理文件名中的非法字符
    safe = name.replace("/", "_").replace("\\", "_").replace(":", "_")
    path = CHAR_DIR / f"{safe}.jpg"
    if img.mode != "RGB":
        img = img.convert("RGB")
    img.save(path, quality=95)
    return path


def load_character_file_exists(name: str) -> bool:
    """角色定妆图文件是否存在（预检用，不解析图片数据）。"""
    if not CHAR_DIR.exists():
        return False
    for f in CHAR_DIR.iterdir():
        if f.stem == name and f.suffix.lower() in SUPPORTED_EXT:
            return True
    return False


# —— Seedream 图生图（多图参考）——
# 复用 modules.stylize 的请求模式，但 prompt 面向分镜。

def _pil_to_data_url(img: Image.Image, max_side: int = 1024) -> str:
    """PIL.Image → data URL（JPEG，长边限制避免超限）。"""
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


def _b64_to_image(b64_str: str) -> Image.Image:
    raw = base64.b64decode(b64_str)
    return Image.open(io.BytesIO(raw))


def generate_panel(
    character_img: Image.Image | None,
    scene_desc: str,
    style_hint: str = "",
    extra_refs: list[Image.Image] | None = None,
) -> Image.Image:
    """生成单格分镜：以角色定妆图为参考，调用 Seedream 图生图。

    参数:
        character_img: 角色定妆 PIL.Image（可为 None，走纯 prompt）
        scene_desc:    场景 + 动作 + 表情描述（中文）
        style_hint:     风格提示（如"写实动漫风""国风水墨"）
        extra_refs:     额外参考图列表（场景参考等），Seedream 4.0 最多 14 张

    返回:
        PIL.Image，该格结果图

    任何错误都抛 MemeError（中文消息）。
    """
    # 延迟导入避免循环
    from modules import stylize as _st

    import requests

    # —— 环境变量 ——
    api_key = os.getenv("ARK_API_KEY")
    base_url = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
    ep = os.getenv("ARK_EP_SEEDREAM")

    if not api_key:
        raise MemeError("未配置 ARK_API_KEY")
    if not ep:
        raise MemeError("未配置 ARK_EP_SEEDREAM")

    # —— 组装参考图数组 ——
    refs: list[str] = []
    if character_img is not None:
        refs.append(_pil_to_data_url(character_img))
    if extra_refs:
        for r in extra_refs:
            refs.append(_pil_to_data_url(r))
    if not refs:
        raise MemeError("至少需要一张参考图（角色定妆图）来生成分镜")

    # Seedream 4.0 限制：最多 14 张参考图
    if len(refs) > 14:
        refs = refs[:14]

    # —— 组装 prompt ——
    style_part = f"，整体风格：{style_hint}" if style_hint else ""
    prompt = (
        "请参考输入的多张图片（第一张是角色定妆照，后面是场景/风格参考），"
        f"生成分镜漫画的一格：{scene_desc}{style_part}。"
        "必须保持角色的脸型、发型、衣着与定妆照一致，只改变动作、表情、场景。"
        "画面为单格漫画分镜，构图清晰，主体突出。"
    )

    # —— 请求 ——
    payload = {
        "model": ep,
        "prompt": prompt,
        "image": refs,
        "size": "2K",
        "sequential_image_generation": "disabled",
        "response_format": "b64_json",
        "watermark": False,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    url = f"{base_url}/images/generations"
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=120)
    except requests.Timeout:
        raise MemeError(f"分镜生成超时（>120s）")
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
        # 审核拦截
        if "审核" in detail or "内容安全" in detail or "blocked" in detail.lower():
            raise MemeError(f"分镜未通过内容安全审核：{detail}")
        raise MemeError(f"API 调用失败（HTTP {resp.status_code}）：{detail}")

    # —— 解析 ——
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


def generate_comic(
    script: list[dict],
    character_imgs: dict[str, Image.Image] | None = None,
    style_hint: str = "",
    progress_cb=None,
) -> list[Image.Image]:
    """按分镜脚本逐格生成，返回每格 PIL.Image。

    参数:
        script:          分镜列表，每项 {"角色": str, "场景": str, "台词": str}
        character_imgs:  角色名→PIL.Image 映射；为 None 时自动从 characters/ 目录读
        style_hint:       全局风格提示
        progress_cb:      回调函数 progress_cb(n, total)，可选用于进度显示

    返回:
        与 script 等长的 PIL.Image 列表。
    """
    total = len(script)
    panels: list[Image.Image] = []

    for i, panel in enumerate(script):
        char_name = panel.get("角色", "").strip()
        scene = panel.get("场景", "").strip()
        dialogue = panel.get("台词", "").strip()

        # —— 加载角色图 ——
        char_img = None
        if char_name:
            if character_imgs and char_name in character_imgs:
                char_img = character_imgs[char_name]
            else:
                try:
                    char_img = load_character(char_name)
                except MemeError:
                    # 角色没定义也可以继续（纯 prompt），但提示一下
                    pass

        # —— 组装场景描述 ——
        scene_desc = scene if scene else f"第 {i + 1} 格分镜"
        if char_name:
            scene_desc = f"{char_name}在{scene_desc}"

        if progress_cb:
            progress_cb(i + 1, total, scene_desc)

        # —— 生成这一格 ——
        try:
            panel_img = generate_panel(char_img, scene_desc, style_hint=style_hint)
        except MemeError as e:
            # 失败时用占位灰色图 + 错误文字（不中断全部）
            from modules.caption import draw_caption
            panel_img = Image.new("RGB", (768, 768), color=(80, 80, 80))
            panel_img = draw_caption(
                panel_img,
                dialogue or f"[第{i+1}格失败]",
                style="subtitle",
            )
            # 不重新抛，记录错误到台词区可能不够——此处用灰底+文字占位

        # 加台词（本地 Pillow，零成本）
        if dialogue:
            from modules.caption import draw_caption
            panel_img = draw_caption(panel_img, dialogue, style="subtitle")

        panels.append(panel_img)

    return panels
