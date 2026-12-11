"""v73 顶部「快速开始」软入口：只导航 + 一句状态，不读写数据。"""
import unittest
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


def _selected(update):
    if isinstance(update, dict):
        return update.get("selected")
    return getattr(update, "selected", None)


class TestQuickStartV73(unittest.TestCase):
    def test_three_buttons_exist(self):
        for text in ("🖼 风格头像", "😂 梗图", "🧩 多格海报"):
            self.assertIn(text, SRC)
        self.assertIn('elem_classes=["quick_start_row"]', SRC)

    def test_quick_functions_and_targets(self):
        style_tab, style_msg = app._quick_style()
        self.assertEqual(_selected(style_tab), "style")
        self.assertIn("已切到风格渲染", style_msg)

        meme_tab, meme_step, meme_msg = app._quick_meme()
        self.assertEqual(_selected(meme_tab), "studio")
        self.assertEqual(_selected(meme_step), "step_prepare")
        self.assertIn("已切到创作工坊", meme_msg)

        grid_tab, grid_step, grid_msg = app._quick_grid()
        self.assertEqual(_selected(grid_tab), "studio")
        self.assertEqual(_selected(grid_step), "step_compose")
        self.assertIn("已切到合成", grid_msg)

    def test_wiring_outputs(self):
        self.assertIn(
            "quick_style_btn.click(_quick_style, outputs=[main_tabs, style_status])", SRC)
        self.assertIn("outputs=[main_tabs, studio_steps, prepare_status]", SRC)
        self.assertIn("outputs=[main_tabs, studio_steps, meme_status]", SRC)

    def test_no_forced_guidance(self):
        self.assertNotIn("gr.Modal", SRC)
        self.assertNotIn("wizard", SRC.lower())
        self.assertNotIn("auto_launch", SRC)
        # 快速开始行不是隐藏 Group，也没有首次访问拦截
        self.assertNotIn('visible=False, elem_classes=["quick_start_row"]', SRC)
        self.assertIn("with gr.Row(elem_classes=[\"quick_start_row\"]):", SRC)
        for fn in ("_quick_style", "_quick_meme", "_quick_grid"):
            body = SRC[SRC.index(f"def {fn}("):SRC.index("def ", SRC.index(f"def {fn}(") + 5)]
            self.assertNotIn("save", body)
            self.assertNotIn("generate", body)
            self.assertNotIn("upload", body)

    def test_quick_row_hidden_in_asset_views(self):
        for cls in ("show-style", "show-elem", "show-works"):
            self.assertIn(f"#view_switcher.{cls} .quick_start_row", SRC)
        self.assertIn("display:none!important;", SRC)
        self.assertNotIn("gr.Modal", SRC)
        self.assertNotIn("wizard", SRC.lower())
        self.assertNotIn("auto_launch", SRC)

    def test_functions_are_navigation_only(self):
        # 连续调用互不影响，返回的状态文案固定
        self.assertEqual(app._quick_style()[1],
                         "💡 已切到风格渲染：上传图片 → 选风格 → 点生成。")
        self.assertEqual(app._quick_meme()[2],
                         "💡 已切到创作工坊：先选/上传主角，或直接点「进入设计」。")
        self.assertEqual(app._quick_grid()[2],
                         "💡 已切到合成：选风格、填场景/梗元素，再生成多格。")


if __name__ == "__main__":
    unittest.main()
