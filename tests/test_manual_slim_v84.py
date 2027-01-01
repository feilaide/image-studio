"""132 手动区简化：风格渲染瘦身 + 创作工坊「4 步向导 → 单页手动合成」静态断言。

只读 app.py 源码做结构断言，零网络、零文件副作用。
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestRemovedFromApp(unittest.TestCase):
    """132 删掉的手动分区别再出现在 app.py 里。"""

    GONE = [
        "studio_steps", "design_tabs", "rd_gen_btn", "sd_gen_btn", "ed_gen_btn",
        "prepare_indie_btn", "char_preview", "revise_btn", "finalize_btn",
        "reopen_btn", "final_image", "child_gen_btn", "fb_feedback_btn",
        "fb_refine_btn", "scene_state",
    ]

    def test_gone_identifiers(self):
        for token in self.GONE:
            self.assertNotIn(token, SRC, token)

    def test_gone_page_texts(self):
        # 向导步骤文案 / 两个运营向折叠区标题
        for text in ("① 准备", "② 设计", "③ 合成", "④ 成品", "进入设计",
                     "结果反哺", "子风格", "我的风格创作", "定稿为成品"):
            self.assertNotIn(text, SRC, text)


class TestStyleTabKept(unittest.TestCase):
    """风格渲染只留主链路 + 一个折叠的「新建风格」。"""

    def test_main_chain_kept(self):
        for token in ("style_gen_btn", "style_sample_gallery", "style_save_btn",
                      "style_send_btn", "style_compare_acc", "style_dropdown",
                      "style_in_img", "style_out_img", "style_extra", "style_use_refs"):
            self.assertIn(token, SRC, token)

    def test_new_style_group_kept(self):
        self.assertIn("➕ 新建风格（保存到风格库）", SRC)
        for token in ("new_style_name", "new_style_desc", "new_style_hint",
                      "new_style_refs", "new_style_manual_prompt",
                      "new_style_ai_btn", "new_style_manual_btn", "new_style_status"):
            self.assertIn(token, SRC, token)


class TestStudioSinglePage(unittest.TestCase):
    """创作工坊 = 一页「手动合成」：左输入、右结果。"""

    def test_input_controls(self):
        for token in ("meme_role", "scene_img", "scene_text", "elem_multiselect",
                      "elem_gallery", "elem_thumb_empty", "meme_style", "provider_dd",
                      "meme_extra", "total_prompt_gen_btn", "meme_prompt_full",
                      "prepare_role_img", "prepare_role_name", "prepare_role_save_btn",
                      "prepare_status"):
            self.assertIn(token, SRC, token)

    def test_result_controls(self):
        for token in ("preview_btn", "preview_image", "round_text",
                      "meme_save_btn", "meme_send_btn", "meme_save_info"):
            self.assertIn(token, SRC, token)

    def test_prompt_inputs_are_new_seven(self):
        i = SRC.index("total_prompt_gen_btn.click(\n        _do_total_prompt_gen,")
        seg = SRC[i:i + 400]
        self.assertIn("inputs=[meme_role, scene_text, elem_multiselect, meme_style, meme_extra,", seg)
        self.assertIn("scene_img, expanded_style_state]", seg)

    def test_preview_inputs_single_page(self):
        i = SRC.index("preview_btn.click(")
        seg = SRC[i:i + 400]
        self.assertIn(
            "inputs=[meme_role, scene_img, scene_text, elem_multiselect, meme_prompt_full, provider_dd]",
            seg,
        )
        self.assertIn("outputs=[preview_image, round_text]", seg)

    def test_save_and_send_use_preview_image(self):
        self.assertIn("meme_save_btn.click(save_meme, preview_image, meme_save_info)", SRC)
        self.assertIn("meme_send_btn.click(send_to_color, preview_image, outputs=[in_img, main_tabs])", SRC)


class TestManualEntry(unittest.TestCase):
    """🛠 手动调试 不再有 studio_steps 输出。"""

    def test_manual_btn_outputs(self):
        i = SRC.index("\n    manual_btn.click(")
        seg = SRC[i:i + 300]
        self.assertIn("outputs=[main_tabs, view_switcher]", seg)
        self.assertNotIn("studio_steps", seg)

    def test_asset_browser_apply_outputs(self):
        i = SRC.index("elem_browser_apply.click(")
        seg = SRC[i:i + 300]
        self.assertIn("outputs=[view_switcher, main_tabs, elem_multiselect,", seg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
