"""v60 合成空态 / 状态落点 / 防连点 / 文案前缀：静态断言，零网络。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLayoutV60(unittest.TestCase):
    def test_thumb_empty(self):
        self.assertIn("elem_thumb_empty = gr.Markdown(", SRC)
        self.assertIn('elem_classes=["lib_empty", "elem_thumb_empty"]', SRC)
        self.assertIn(".elem_thumb_empty{max-height:180px!important;", SRC)
        self.assertIn("elem_multiselect, [elem_gallery, elem_thumb_empty]", SRC)
        self.assertIn("gr.update(value=items, visible=has), gr.update(visible=not has)", SRC)

    def test_no_raise_error(self):
        self.assertNotIn("raise gr.Error", SRC)
        self.assertIn('gr.Warning("⚠️ 请先选择主角角色")', SRC)
        self.assertIn('"⚠️ 请先选择主角角色"', SRC)
        self.assertIn("outputs=[meme_prompt_full, meme_status]", SRC)

    def test_loading_buttons(self):
        self.assertEqual(SRC.count('"⏳ 生成中…"'), 3)
        self.assertEqual(SRC.count('trigger_mode="once"'), 3)
        for label in ('"🎨 开始生成"', '"🖼️ 生成角色定妆图"',
                      '"✨ 整体生成总提示词（多图多模态）"'):
            self.assertIn(label, SRC)

    def test_message_prefixes(self):
        warnings = re.findall(r'gr\.Warning\((f?)"([^"]+)"', SRC)
        bad = [t for _, t in warnings if not t.startswith(("❌", "⚠️", "✅"))]
        self.assertEqual(bad, [])
        self.assertNotIn("🖼️ 请先上传图片", SRC)
        self.assertNotIn("🎭 请先选择主角角色", SRC)
        self.assertNotIn("✏️ 还没有提示词", SRC)

    def test_status_prefixes(self):
        self.assertGreaterEqual(SRC.count("✅ 已保存到本地"), 3)
        for s in ("⚠️ 请先上传并处理图片", "⚠️ 请先生成风格化结果再保存",
                  "⚠️ 请先生成梗图再保存", "⚠️ 请填写元素名称"):
            self.assertIn(s, SRC)


if __name__ == "__main__":
    unittest.main()
