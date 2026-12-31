"""本地 Pillow 加字 + 多格拼接：零网络请求，零调用成本。

功能：
    draw_caption(img, text, style="subtitle")  — 底部字幕条 / 对白气泡 / 自由贴字
    draw_speech_bubble(img, text, x, y)        — 在指定位置画对白气泡
    compose_panels(panels, grid="2x2")          — 多格按网格拼成整图

字体探测链：msyh.ttc → simhei.ttf → simsun.ttc → Deng.ttf（全部不存在则返回 None）。
描边用 ImageDraw 画两层，先粗边后填色。
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# —— 字体探测链 ——
FONT_DIR = Path("C:/Windows/Fonts")
FONT_CANDIDATES = [
    FONT_DIR / "msyh.ttc",
    FONT_DIR / "msyhbd.ttc",
    FONT_DIR / "simhei.ttf",
    FONT_DIR / "simsun.ttc",
    FONT_DIR / "Deng.ttf",
    FONT_DIR / "STKAITI.TTF",
    FONT_DIR / "STXIHEI.TTF",
]

FONT_PATH: Path | None = None


def _detect_font() -> Path | None:
    global FONT_PATH
    if FONT_PATH is not None and FONT_PATH.exists():
        return FONT_PATH
    for p in FONT_CANDIDATES:
        if p.exists():
            FONT_PATH = p
            return p
    return None


def list_available_fonts() -> list[str]:
    """返回探测到的可用中文字体路径列表（只读，不修改）。"""
    found = []
    for p in FONT_CANDIDATES:
        if p.exists():
            found.append(str(p))
    return found


# —— 自动换行 ——

def _wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """按像素宽度自动换行（支持中英文混合、标点不拆）。"""
    if not text:
        return [""]
    lines = []
    current = ""
    for ch in text:
        candidate = current + ch
        w, _ = font.getbbox(candidate)[2:]
        if w <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = ch
            # 如果单个字符就超宽，硬塞
            fw, _ = font.getbbox(ch)[2:]
            if fw > max_width:
                # 强制加入这字符，下一行
                lines.append(current)
                current = ""
    if current:
        lines.append(current)
    # 最多 5 行，超出截断
    if len(lines) > 5:
        lines = lines[:5]
        lines[-1] += "…"
    return lines


# —— 描边文字绘制 ——

def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int] = (255, 255, 255),
    outline: tuple[int, int, int] = (0, 0, 0),
    outline_width: int = 3,
    line_spacing: int = 6,
):
    """画多行描边文字。xy 为左上角。"""
    x, y = xy
    for line in lines:
        # 描边：8 方向
        for dx in range(-outline_width, outline_width + 1):
            for dy in range(-outline_width, outline_width + 1):
                if dx * dx + dy * dy <= outline_width * outline_width:
                    draw.text((x + dx, y + dy), line, font=font, fill=outline)
        # 填充
        draw.text((x, y), line, font=font, fill=fill)
        # 算这行高，推进 y
        bbox = font.getbbox(line)
        y += bbox[3] - bbox[1] + line_spacing


# —— 字幕条（底部黑条 + 白字）——

def draw_caption(
    img: Image.Image,
    text: str,
    style: str = "subtitle",
    font_path: Path | None = None,
) -> Image.Image:
    """在图片上加字幕。

    style:
        "subtitle"  — 底部黑色半透明条 + 白字黑边（默认）
        "bar"       — 同 subtitle，别名
        "poster"    — 海报大字：无黑条，白字粗黑描边，水平居中贴在画面下方（距底约 5% 高），最多 2 行
        "bubble"    — 右上角对白气泡（指向右下角色）
        "free"      — 左上角自由贴字（半透明黑底）

    返回新 PIL.Image，不修改原图。
    """
    if not text or not text.strip():
        return img.copy()

    # —— 字体 ——
    fp = font_path or _detect_font()
    if fp is None:
        return img.copy()  # 没字体就不加
    w0, h0 = img.size
    base_font_size = max(24, min(64, w0 // 14))

    if style == "poster":
        # 120 号：海报大字单独用更大的字号
        poster_size = max(48, min(150, int(h0 * 0.085)))
        return _draw_poster_text(img, text, ImageFont.truetype(str(fp), poster_size))

    font = ImageFont.truetype(str(fp), base_font_size)
    if style == "bubble":
        return _draw_speech_bubble(img, text, font)
    if style == "free":
        return _draw_free_text(img, text, font)

    # subtitle / bar / 未知 style：底部字幕条，字号按画面高度走（120 号）
    sub_size = max(28, min(72, int(h0 * 0.045)))
    return _draw_subtitle_bar(img, text, ImageFont.truetype(str(fp), sub_size))


def _draw_poster_text(
    img: Image.Image, text: str, font: ImageFont.FreeTypeFont
) -> Image.Image:
    """120 号：海报大字——无黑条、白字粗黑描边、逐行水平居中、贴在画面下方。"""
    w0, h0 = img.size
    wrapped = _wrap_text(text, font, int(w0 * 0.86))
    truncated = len(wrapped) > 2
    lines = wrapped[:2]
    if truncated:
        lines[-1] += "…"

    bbox_any = font.getbbox("测试")
    line_h = bbox_any[3] - bbox_any[1]
    spacing = int(font.size * 0.18)
    total_h = len(lines) * line_h + (len(lines) - 1) * spacing

    result = img.copy()
    if result.mode != "RGB":
        result = result.convert("RGB")
    draw = ImageDraw.Draw(result)

    outline_width = max(3, font.size // 10)
    y = h0 - int(h0 * 0.05) - total_h
    for line in lines:
        lw = draw.textlength(line, font=font)
        x = int((w0 - lw) / 2)
        _draw_outlined_text(
            draw,
            (x, y),
            [line],
            font,
            fill=(255, 255, 255),
            outline=(0, 0, 0),
            outline_width=outline_width,
            line_spacing=0,
        )
        y += line_h + spacing
    return result


def _draw_subtitle_bar(img: Image.Image, text: str, font: ImageFont.FreeTypeFont) -> Image.Image:
    w0, h0 = img.size
    max_text_w = int(w0 * 0.85)
    lines = _wrap_text(text, font, max_text_w)

    bbox_any = font.getbbox("测试")
    line_h = bbox_any[3] - bbox_any[1]
    total_text_h = len(lines) * line_h + (len(lines) - 1) * 6

    bar_h = total_text_h + 24  # 上下各 12 padding
    bar_img = Image.new("RGBA", (w0, bar_h), (0, 0, 0, 220))  # 半透明黑

    # 贴到原图底部
    result = img.copy()
    if result.mode != "RGBA":
        result = result.convert("RGBA")
    result.paste(bar_img, (0, h0 - bar_h), bar_img)
    result = result.convert("RGB")

    draw = ImageDraw.Draw(result)
    text_y = h0 - bar_h + 12
    outline_width = max(1, font.size // 18)
    # 120 号：逐行水平居中（原来整块 85% 文本框左对齐，多行会明显偏左）
    y = text_y
    for line in lines:
        lw = draw.textlength(line, font=font)
        x = int((w0 - lw) / 2)
        _draw_outlined_text(
            draw,
            (x, y),
            [line],
            font,
            fill=(255, 255, 255),
            outline=(0, 0, 0),
            outline_width=outline_width,
            line_spacing=0,
        )
        bbox = font.getbbox(line)
        y += bbox[3] - bbox[1] + 6
    return result


def _draw_speech_bubble(img: Image.Image, text: str, font: ImageFont.FreeTypeFont) -> Image.Image:
    w0, h0 = img.size
    max_text_w = int(w0 * 0.55)
    lines = _wrap_text(text, font, max_text_w)

    bbox_any = font.getbbox("测试")
    line_h = bbox_any[3] - bbox_any[1]
    total_text_h = len(lines) * line_h + (len(lines) - 1) * 6
    padding = 18
    bubble_w = max_text_w + padding * 2
    bubble_h = total_text_h + padding * 2

    x0 = w0 - bubble_w - 20
    y0 = 20

    result = img.copy()
    draw = ImageDraw.Draw(result)

    # 圆角矩形气泡
    radius = 20
    draw.rounded_rectangle(
        [x0, y0, x0 + bubble_w, y0 + bubble_h],
        radius=radius,
        fill=(255, 255, 255),
        outline=(0, 0, 0),
        width=3,
    )
    # 小尾巴（指向右下角色）
    tail_size = 25
    tail_x = x0 + bubble_w - 30
    tail_y = y0 + bubble_h
    draw.polygon(
        [(tail_x, tail_y), (tail_x + tail_size, tail_y), (tail_x, tail_y + tail_size)],
        fill=(255, 255, 255),
        outline=(0, 0, 0),
    )

    # 字
    text_x = x0 + padding
    text_y = y0 + padding
    _draw_outlined_text(
        draw,
        (text_x, text_y),
        lines,
        font,
        fill=(30, 30, 30),
        outline=(255, 255, 255),
        outline_width=max(1, font.size // 22),
    )
    return result


def _draw_free_text(img: Image.Image, text: str, font: ImageFont.FreeTypeFont) -> Image.Image:
    w0, h0 = img.size
    max_text_w = int(w0 * 0.6)
    lines = _wrap_text(text, font, max_text_w)

    bbox_any = font.getbbox("测试")
    line_h = bbox_any[3] - bbox_any[1]
    total_text_h = len(lines) * line_h + (len(lines) - 1) * 6
    padding = 10
    box_w = max_text_w + padding * 2
    box_h = total_text_h + padding * 2

    result = img.copy()
    draw = ImageDraw.Draw(result)

    draw.rectangle(
        [15, 15, 15 + box_w, 15 + box_h],
        fill=(0, 0, 0, 180) if result.mode == "RGBA" else (0, 0, 0),
    )

    if result.mode == "RGBA":
        # 透明底要重画
        from PIL import ImageFilter
        result_rgb = result.convert("RGB")
        draw = ImageDraw.Draw(result_rgb)
        draw.rectangle([15, 15, 15 + box_w, 15 + box_h], fill=(0, 0, 0))
        result = result_rgb

    _draw_outlined_text(
        draw,
        (15 + padding, 15 + padding),
        lines,
        font,
        fill=(255, 255, 255),
        outline=(0, 0, 0),
        outline_width=max(1, font.size // 18),
    )
    return result


# —— 失败格红色标识 ——

def draw_failed_panel(img: Image.Image, message: str = "本格生成失败") -> Image.Image:
    """在灰色占位图上加红色半透明 overlay 和「本格生成失败」红字。"""
    from PIL import Image as _PIL, ImageDraw as _IDraw, ImageFont as _IFont

    w, h = img.size
    result = img.copy()
    if result.mode != "RGBA":
        result = result.convert("RGBA")

    # 半透明红 overlay（覆盖整个画面）
    overlay = _PIL.new("RGBA", (w, h), (200, 0, 0, 120))
    result = _PIL.alpha_composite(result, overlay).convert("RGB")

    # 红字黑边提示
    fp = _detect_font()
    if fp is not None:
        draw = _IDraw.Draw(result)
        font_size = max(28, min(56, w // 18))
        font = _IFont.truetype(str(fp), font_size)
        text = f"⚠️  {message}"
        bbox = font.getbbox(text)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = (w - tw) // 2
        ty = (h - th) // 2
        _draw_outlined_text(
            draw,
            (tx, ty),
            [text],
            font,
            fill=(255, 255, 255),
            outline=(160, 0, 0),
            outline_width=max(1, font_size // 12),
        )

    return result


# —— 多格拼接 ——

def compose_panels(
    panels: list[Image.Image],
    grid: str = "2x2",
    bg_color: tuple[int, int, int] = (255, 255, 255),
    gap: int = 24,
    border: int = 2,
) -> Image.Image:
    """按网格把多格拼成整图。

    grid 支持：
        "1xN"   — 一行 N 列
        "Nx1"   — N 行一列
        "2x2"   — 2×2 四宫格
        "3x3"   — 3×3 九宫格
        整数 N  — 2xN/ceil(N/2)x2 自动

    如果 panels 数量不足 grid 容量，空白位置用 bg_color 填充。
    每格自动裁剪为统一正方形尺寸（取所有面板的平均短边）。
    """
    if not panels:
        raise ValueError("panels 不能为空")

    # —— 解析 grid ——
    grid = grid.strip()
    if grid == "2x2":
        cols, rows = 2, 2
    elif grid == "3x3":
        cols, rows = 3, 3
    elif "x" in grid.lower():
        parts = grid.lower().split("x")
        cols, rows = int(parts[0]), int(parts[1])
    elif grid.isdigit():
        n = int(grid)
        cols = 2
        rows = (n + 1) // 2
    else:
        cols, rows = 2, 2

    # —— 统一每格尺寸（取所有面板的最小短边）——
    target = min(min(p.size) for p in panels)
    target = max(384, target)

    def fit_square(img: Image.Image, size: int) -> Image.Image:
        """居中裁剪为正方形 size×size。"""
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        cropped = img.crop((left, top, left + side, top + side))
        return cropped.resize((size, size), Image.LANCZOS)

    # —— 每格处理（加 2px 黑边）——
    processed = []
    for p in panels:
        sq = fit_square(p, target)
        # 加边框
        if border > 0:
            sq2 = Image.new("RGB", (target + border * 2, target + border * 2), (0, 0, 0))
            sq2.paste(sq, (border, border))
            sq = sq2
        processed.append(sq)

    # 填充空白格
    total_cells = rows * cols
    while len(processed) < total_cells:
        blank = Image.new("RGB", (target + border * 2, target + border * 2), bg_color)
        processed.append(blank)

    # —— 画布 ——
    cell_w = target + border * 2
    cell_h = target + border * 2
    canvas_w = cols * cell_w + (cols + 1) * gap
    canvas_h = rows * cell_h + (rows + 1) * gap
    canvas = Image.new("RGB", (canvas_w, canvas_h), bg_color)

    # —— 粘贴 ——
    for idx in range(total_cells):
        r = idx // cols
        c = idx % cols
        x = gap + c * (cell_w + gap)
        y = gap + r * (cell_h + gap)
        canvas.paste(processed[idx], (x, y))

    return canvas
