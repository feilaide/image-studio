"""v58 成品配平 / Toast 同行 / 按钮不换行：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLayoutV58(unittest.TestCase):
    def test_studio_result_stack(self):
        # 132：单页手动合成右列顺序 = 生成预览 → 预览图 → 状态 → 保存 / 送回调色 → 保存结果
        i0 = SRC.index('elem_id="studio_preview_btn"')
        i1 = SRC.index("preview_image = gr.Image(")
        i2 = SRC.index("round_text = gr.Textbox(")
        i3 = SRC.index('meme_save_btn = gr.Button("💾 保存图片"', i0)
        i4 = SRC.index('meme_send_btn = gr.Button("↩️ 送回调色"', i0)
        i5 = SRC.index("meme_save_info = gr.Textbox(", i0)
        self.assertTrue(i0 < i1 < i2 < i3 < i4 < i5)

    def test_final_css(self):
        i = SRC.index("/* ===== v58 G1")
        i = SRC.index(".final_ctrl{", i)
        block = SRC[i:SRC.index("}", i) + 1]
        self.assertIn("align-self:stretch!important", block)
        self.assertIn("position:static!important", block)
        j = SRC.index(".final_status{")
        self.assertIn("flex:1 1 auto!important", SRC[j:j + 200])

    def test_style_rows_balance(self):
        self.assertIn('elem_classes=["style_ref_col"]', SRC)
        # 子风格右列已随「子风格延展」一起删掉（132）
        self.assertNotIn('elem_classes=["child_ref_col"]', SRC)
        self.assertIn(".style_create_row{align-items:stretch!important;}", SRC)

    def test_toast_inline(self):
        self.assertIn(".toast-body{display:grid!important;", SRC)
        self.assertIn(".toast-body .toast-messages{grid-column:2!important;", SRC)
        self.assertIn(".toast-title-row{display:none!important;}", SRC)

    def test_button_nowrap(self):
        self.assertIn('"↩️ 送回调色"', SRC)
        self.assertNotIn("载入智能调色", SRC)
        self.assertIn(".final_card button{white-space:nowrap!important;}", SRC)


if __name__ == "__main__":
    unittest.main()
