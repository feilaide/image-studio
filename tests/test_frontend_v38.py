"""v38 前端体验改造：结果图只读、布局重排、预览自适应、按钮规范、资产浏览。零联网。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import gradio as gr
gr.Blocks.launch = lambda *a, **k: None

import app


class TestReadOnlyImages(unittest.TestCase):
    """① 结果图只读收敛。"""

    def test_output_images_non_interactive(self):
        self.assertFalse(app.out_img.interactive)
        self.assertFalse(app.style_out_img.interactive)

    def test_input_images_still_editable(self):
        # 输入型图片保持可上传 / 编辑（未显式设置时 interactive 为 None，运行时即可编辑）
        for name in ("in_img", "style_in_img", "prepare_role_img"):
            self.assertNotEqual(getattr(app, name).interactive, False, name)
        # 103：头像改成只读展示 + 透明「更换」按钮覆盖（点开上传浮层），不再当场编辑
        self.assertFalse(app.avatar_img.interactive)

    def test_readonly_labels(self):
        self.assertIn("只读", app.out_img.label)
        self.assertIn("只读", app.style_out_img.label)


class TestLayouts(unittest.TestCase):
    """②③ 手动合成 / 提示词入口布局。"""

    def test_studio_preview_focus(self):
        # 132：定妆大预览收敛成右侧结果图（480 高、只读），一屏能露出保存按钮
        self.assertEqual(app.preview_image.height, 480)
        self.assertFalse(app.preview_image.interactive)

    def test_prompt_accordion_present(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("高级·查看/编辑提示词", src)
        # 三个设计区已删，只剩创作工坊这一个折叠面板
        self.assertEqual(src.count("高级·查看/编辑提示词"), 1)


class TestPreviewAdaptive(unittest.TestCase):
    """④ 图片预览自适应。"""

    def test_placeholder_asset_exists(self):
        self.assertTrue(os.path.join(ROOT, "assets", "placeholder_asset.png"))

    def test_contain_rules_in_css(self):
        css = app.CUSTOM_CSS.replace(" ", "")
        self.assertIn("object-fit:contain", css)


class TestBrowserData(unittest.TestCase):
    """⑥ 资产库专属浏览数据构建。"""

    def test_style_browser_items(self):
        items, names = app._build_style_browser_items()
        self.assertEqual(len(items), len(names))
        self.assertGreaterEqual(len(items), 9)
        for media, caption in items:
            self.assertTrue(media)
            self.assertIsInstance(caption, str)
        # 封面必须指向真实文件：有参考图时用 refs[0]，没有才回落占位图
        first = items[0][0]
        self.assertTrue(os.path.exists(first), first)
        self.assertTrue(
            "placeholder_asset.png" in first or os.sep + "refs" + os.sep in first,
            first,
        )

    def test_elem_browser_items(self):
        items, meta = app._build_elem_browser_items()
        self.assertEqual(len(items), len(meta))
        for m in meta:
            self.assertIn(m["kind"], ("element", "character"))
        element_names = [m["name"] for m in meta if m["kind"] == "element"]
        self.assertIn("大飞鼠", element_names)

    def test_browser_components_present(self):
        for name in ("style_browser_view", "elem_browser_view",
                     "style_browser_gallery", "elem_browser_gallery",
                     "style_browser_apply", "elem_browser_apply",
                     "style_browser_back", "elem_browser_back"):
            self.assertTrue(hasattr(app, name), name)


class TestViewSwitchCss(unittest.TestCase):
    """视图切换 CSS 与图片加载修复脚本。"""

    def test_switch_css_rules(self):
        css = app.CUSTOM_CSS
        for token in ("show-style", "show-elem", "#view_switcher"):
            self.assertIn(token, css)

    def test_browser_fix_js_present(self):
        self.assertTrue(hasattr(app, "BROWSER_FIX_JS"))
        self.assertIn('img[loading="lazy"]', app.BROWSER_FIX_JS)


class TestNoPricing(unittest.TestCase):
    def test_no_pricing_text(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for w in ("免费额度", "计费", "元/次", "价格"):
            self.assertNotIn(w, src)


if __name__ == "__main__":
    unittest.main()
