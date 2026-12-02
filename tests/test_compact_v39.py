"""v39 紧凑化：Radio/大按钮收缩、合成区排布。零联网。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import gradio as gr
gr.Blocks.launch = lambda *a, **k: None

import app


class TestRadioCompact(unittest.TestCase):
    def test_radio_wrap_fit_content(self):
        css = app.CUSTOM_CSS.replace(" ", "")
        self.assertIn("fieldset.wrap:has(>label)", css)
        self.assertIn("width:fit-content", css)

    def test_radio_label_no_grow(self):
        css = app.CUSTOM_CSS.replace(" ", "")
        self.assertIn("flex:00auto", css)
        self.assertIn("padding:018px", css)
        # 旧的均分撑满规则应已移除
        self.assertNotIn("flex:110", css)


class TestLargeButtonShrink(unittest.TestCase):
    def test_lg_button_rule(self):
        css = app.CUSTOM_CSS.replace(" ", "")
        self.assertIn("button.lg:not(.module-nav):not(.sidebar-nav)", css)
        self.assertIn("min-width:200px", css)


class TestComposeLayout(unittest.TestCase):
    def test_layout_source(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        # provider_dd 与提示文字同处一个 Row，用 Column 1:2 分配宽度
        self.assertIn("with gr.Column(scale=1, min_width=180):", src)
        self.assertIn("with gr.Column(scale=2):", src)
        # 变量名保持不变，事件绑定仍可引用
        for name in ("meme_style", "provider_dd", "total_prompt_gen_btn"):
            self.assertIn(name, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
