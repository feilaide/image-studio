"""生成资产浏览用的通用占位图（无参考图的风格/元素共用）。

运行：python tools/make_placeholder.py
输出：assets/placeholder_asset.png
说明：这是中性占位图，不是品牌资产；奶油暖白 + 暖灰线框 + 图片图标。
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent.parent / "assets" / "placeholder_asset.png"

W = H = 560
BG = (252, 250, 245, 255)      # --is-inner #FCFAF5
LINE = (201, 192, 176, 255)    # 暖灰
INK2 = (122, 135, 148, 255)    # --is-ink2


def _font(size: int):
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main():
    img = Image.new("RGBA", (W, H), BG)
    d = ImageDraw.Draw(img)

    # 圆角外框
    d.rounded_rectangle([24, 24, W - 24, H - 24], radius=26, outline=LINE, width=4)

    # 中央图片线框：圆角矩形 + 两个山形 + 太阳
    fx0, fy0, fx1, fy1 = 150, 150, 410, 330
    d.rounded_rectangle([fx0, fy0, fx1, fy1], radius=16, outline=LINE, width=5)
    d.ellipse([318, 172, 356, 210], outline=LINE, width=5)          # 太阳
    d.line([fx0 + 14, 300, 235, 235, 285, 280, 330, 250, fx1 - 14, 300],
           fill=LINE, width=6, joint="curve")                        # 山形

    # 文案
    f = _font(34)
    text = "暂无参考图"
    box = d.textbbox((0, 0), text, font=f)
    tw = box[2] - box[0]
    d.text(((W - tw) / 2, 380), text, font=f, fill=INK2)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(OUT, "PNG")
    print("saved:", OUT)


if __name__ == "__main__":
    main()
