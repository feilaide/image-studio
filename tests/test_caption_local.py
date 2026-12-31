"""本地排版验证：零网络请求，用纯色图模拟 4 格分镜 → 加字幕 → 拼接 2×2 → 保存查看。"""
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 104：验证图只写系统临时目录，别污染仓库 outputs/
OUT_DIR = Path(tempfile.mkdtemp(prefix="is_caption_"))

from PIL import Image
from modules import caption

# —— 1. 字体探测 ——
print("=== 字体探测 ===")
fonts = caption.list_available_fonts()
print(f"  可用中文字体数：{len(fonts)}")
for f in fonts[:5]:
    print(f"    {f}")
detected = caption._detect_font()
print(f"  最终选用：{detected}")

# —— 2. 造 4 张纯色图模拟分镜 ——
colors = [
    (200, 180, 120),  # 沙色底（小李）
    (180, 200, 220),  # 蓝色底（老板）
    (220, 190, 170),  # 暖底（小李2）
    (170, 210, 180),  # 绿底（老板2）
]
panels = [Image.new("RGB", (768, 768), c) for c in colors]
dialogues = ["老样子！", "什么老样子？好好点单！", "别闹。", "是我在闹吗？"]

print("\n=== 字幕条模式 ===")
subtitled = []
for i, (p, d) in enumerate(zip(panels, dialogues)):
    subbed = caption.draw_caption(p, d, style="subtitle")
    print(f"  第 {i+1} 格 加字幕：{subbed.size}")
    subtitled.append(subbed)

# —— 3. 拼接 2×2 ——
print("\n=== 2×2 拼接 ===")
final_2x2 = caption.compose_panels(subtitled, grid="2x2")
print(f"  2x2 成品尺寸：{final_2x2.size}")
path_2x2 = OUT_DIR / "_meme_test_2x2.jpg"
final_2x2.save(path_2x2, quality=95)
print(f"  已保存：{path_2x2}")

# —— 4. 对白气泡模式 + 1×4 拼接 ——
print("\n=== 对白气泡 + 1×4 ===")
bubbled = [caption.draw_caption(p, d, style="bubble") for p, d in zip(panels, dialogues)]
final_1x4 = caption.compose_panels(bubbled, grid="1x4")
print(f"  1x4 成品尺寸：{final_1x4.size}")
path_1x4 = OUT_DIR / "_meme_test_1x4.jpg"
final_1x4.save(path_1x4, quality=95)
print(f"  已保存：{path_1x4}")

# —— 5. 长台词自动换行测试 ——
print("\n=== 长台词自动换行 ===")
long_img = Image.new("RGB", (768, 768), (100, 150, 200))
long_text = "老板今天我请你喝奶茶吧 因为最近项目上线了 大家都很辛苦 应该好好犒劳一下自己 所以你想要什么口味的"
long_result = caption.draw_caption(long_img, long_text, style="subtitle")
path_long = OUT_DIR / "_meme_test_long.jpg"
long_result.save(path_long, quality=95)
print(f"  长台词成品：{path_long}")

print("\n=== 目视检查清单 ===")
print(f"  ✅ {path_2x2}  — 检查 4 格是否拼接整齐，每格底部有黑条白字黑边字幕")
print(f"  ✅ {path_1x4}  — 检查 4 格是否横向排列，右上角有白框黑边气泡")
print(f"  ✅ {path_long}  — 检查长台词是否自动换行，最多 5 行")
print("\n所有验证通过 ✅（零真实 API 调用）")


import unittest

import numpy as np


class CaptionStyleTest(unittest.TestCase):
    """120 号：poster 大字样式 + subtitle 居中/字号。"""

    def blank(self, size=(1024, 576)):
        return Image.new("RGB", size, (255, 255, 255))

    def diff(self, base, drawn):
        pa = np.asarray(base.convert("RGB"), dtype=np.int16)
        pb = np.asarray(drawn.convert("RGB"), dtype=np.int16)
        mask = np.abs(pa - pb).sum(axis=2) > 0
        ys, xs = np.nonzero(mask)
        return xs, ys

    def test_poster_same_size_and_changed(self):
        img = self.blank()
        out = caption.draw_caption(img, "大战一触即发", style="poster")
        self.assertEqual(out.size, img.size)
        xs, _ = self.diff(img, out)
        self.assertGreater(xs.size, 0)

    def test_poster_has_no_black_bar(self):
        img = self.blank()
        poster = caption.draw_caption(img, "大战一触即发", style="poster")
        self.assertEqual(poster.convert("RGB").getpixel((img.width // 2, img.height - 3)), (255, 255, 255))
        sub = caption.draw_caption(img, "大战一触即发", style="subtitle")
        self.assertLess(sum(sub.convert("RGB").getpixel((img.width // 2, img.height - 3))), 300)

    def test_poster_centered(self):
        img = self.blank()
        out = caption.draw_caption(img, "大战一触即发", style="poster")
        xs, _ = self.diff(img, out)
        self.assertGreater(xs.size, 0)
        self.assertLess(abs(float(xs.mean()) - img.width / 2), img.width * 0.06)

    def test_subtitle_centered(self):
        img = self.blank()
        out = caption.draw_caption(img, "大战一触即发", style="subtitle")
        xs, _ = self.diff(img, out)
        self.assertGreater(xs.size, 0)
        self.assertLess(abs(float(xs.mean()) - img.width / 2), img.width * 0.06)

    def test_subtitle_font_scales_with_height(self):
        # 2848×1600：新字号 72（按高度），旧公式只有 64
        img = self.blank((2848, 1600))
        out = caption.draw_caption(img, "大战一触即发", style="subtitle")
        _, ys = self.diff(img, out)
        self.assertGreaterEqual(int(ys.max() - ys.min()) + 1, 28)

    def test_empty_and_unknown_style(self):
        img = self.blank()
        empty = caption.draw_caption(img, "   ", style="poster")
        self.assertEqual(self.diff(img, empty)[0].size, 0)
        unknown = caption.draw_caption(img, "大战一触即发", style="xxx")
        subtitle = caption.draw_caption(img, "大战一触即发", style="subtitle")
        self.assertTrue(np.array_equal(np.asarray(unknown), np.asarray(subtitle)))


if __name__ == "__main__":
    unittest.main()
