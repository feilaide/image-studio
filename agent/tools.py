"""Agent 的工具箱：把产品里已有的资产与本地能力包成可调用的小函数。

这里不重复实现业务：风格、元素、角色、加字、对照图都复用现有模块。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from modules import elements, meme, style_lab

FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\simsun.ttc"),
]

STYLE_ALIASES = {
    "工笔": "国风工笔",
    "国风": "国风工笔",
    "油画": "古典油画",
    "水彩": "水彩",
    "电影": "电影感",
    "胶片": "电影感",
    "赛博": "赛博朋克",
    "霓虹": "赛博朋克",
    "皮克斯": "3D皮克斯",
    "3D": "3D皮克斯",
    "吉卜力": "吉卜力手绘",
    "宫崎骏": "吉卜力手绘",
    "动漫": "日系动漫",
    "二次元": "日系动漫",
}


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return ImageFont.load_default()


def style_names() -> list[str]:
    try:
        return [s["name"] for s in style_lab.list_styles()]
    except Exception:
        return []


def match_style(text: str) -> str:
    """从一句话里找风格：先精确匹配风格名，再匹配常用别名。"""
    text = str(text or "")
    if not text.strip():
        return ""
    names = style_names()
    for name in names:
        if name and name in text:
            return name
    for alias, name in STYLE_ALIASES.items():
        if alias in text and name in names:
            return name
    return ""


def style_prompt(name: str) -> str:
    if not name:
        return ""
    try:
        return style_lab.get_style_prompt(name)
    except Exception:
        return ""


def style_refs(name: str, limit: int = 2) -> list[Image.Image]:
    """优先取去主体的质感卡；没有就回退原参考图。坏图跳过。"""
    if not name:
        return []
    paths: list[Path] = []
    try:
        found = style_lab._find_style_dir(name)  # noqa: SLF001 - 同项目内部工具
        if found is not None:
            cards = sorted((Path(found[1]) / "texture_cards").glob("*.jpg"))
            paths = cards[:limit]
    except Exception:
        paths = []
    if not paths:
        try:
            paths = list(style_lab.get_style_refs(name, limit=limit))
        except Exception:
            paths = []
    out: list[Image.Image] = []
    for p in paths:
        try:
            with Image.open(p) as im:
                out.append(im.convert("RGB").copy())
        except Exception:
            continue
    return out


def element_names() -> list[str]:
    try:
        return [e.get("name", "") for e in elements.list_elements() if e.get("name")]
    except Exception:
        return []


def find_elements(text: str, limit: int = 3) -> list[str]:
    text = str(text or "")
    if not text:
        return []
    hits = [name for name in element_names() if name and name in text]
    return hits[:limit]


def element_image(name: str) -> Image.Image | None:
    try:
        _meta, img = elements.load_element(name)
        return img.convert("RGB") if img is not None else None
    except Exception:
        return None


def character_names() -> list[str]:
    try:
        return [n for n in meme.list_characters() if n]
    except Exception:
        return []


def character_image(name: str) -> Image.Image | None:
    if not name:
        return None
    try:
        img = meme.load_character(name)
        return img.convert("RGB") if img is not None else None
    except Exception:
        return None


def image_health(img: Image.Image | None) -> dict:
    """本地体检：尺寸、亮度、是否接近空白。零成本。"""
    if img is None:
        return {"ok": False, "reason": "没有图片"}
    try:
        arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    except Exception as e:
        return {"ok": False, "reason": f"图片无法读取：{e}"}
    if arr.size == 0:
        return {"ok": False, "reason": "图片为空"}
    std = float(arr.std())
    mean = float(arr.mean())
    w, h = img.size
    if min(w, h) < 128:
        return {"ok": False, "reason": f"图片太小（{w}×{h}）", "w": w, "h": h}
    if std < 3.0:
        return {"ok": False, "reason": "图片接近纯色，可能是一片空白", "w": w, "h": h}
    return {
        "ok": True, "w": w, "h": h, "mean": round(mean, 1), "std": round(std, 1),
        "aspect": round(w / h, 3) if h else 0,
    }


def save_compare(before: Image.Image, after: Image.Image, path: str | Path,
                 title: str = "Image Studio · Agent", left: str = "原图",
                 right: str = "成品") -> str:
    """生成横向对照图：左原图右成品，顶部标题、底部小字。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    th = 220
    gap = 16
    top = 56
    bottom = 40

    def _fit(im: Image.Image) -> Image.Image:
        im = im.convert("RGB")
        w, h = im.size
        ratio = min(th / max(1, h), 1.0)
        return im.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.LANCZOS)

    a, b = _fit(before), _fit(after)
    width = a.width + gap + b.width + 48
    height = top + max(a.height, b.height) + bottom
    canvas = Image.new("RGB", (width, height), (247, 244, 238))
    draw = ImageDraw.Draw(canvas)
    draw.text((24, 18), title[:60], fill=(46, 58, 68), font=_font(20))
    y = top
    canvas.paste(a, (24, y))
    canvas.paste(b, (24 + a.width + gap, y))
    small = _font(14)
    draw.text((24, height - 30), left, fill=(122, 135, 148), font=small)
    draw.text((24 + a.width + gap, height - 30), right, fill=(122, 135, 148), font=small)
    canvas.save(path, quality=92)
    return str(path)
