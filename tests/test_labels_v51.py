"""v51 标签与空状态规范化：静态断言，零网络。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLabelsV51(unittest.TestCase):
    def test_labels_shortened(self):
        pairs = [
            ('label="选择风格"', "选择风格（内置 + 专属风格，缩进表示子风格）"),
            ('label="参考图"', "多图紧凑缩略"),
            ('label="风格 Prompt"', "风格 prompt（80~150 字）"),
            ('label="父风格"', "父风格（从全部风格选，含内置与自定义）"),
            ('label="差异化描述"', "差异化描述（必填：与父风格的不同）"),
            ('label="目标风格"', "目标风格（把当前结果反哺给它）"),
            ('label="修改提示词"', "修改提示词（填一句修改建议）"),
            ('label="总提示词"', "总提示词（AI 生成后可微调，最终以此为准）"),
            ('label="风格卡片"', "风格卡片（无参考图的内置风格显示占位）"),
            ('label="保存名称"', "时填写名称"),
        ]
        for new, old in pairs:
            self.assertIn(new, SRC)
            self.assertNotIn(old, SRC)

    def test_terms_removed(self):
        for term in ("紧凑缩略", "仅作输入素材", "两回事", "整行",
                     "原样平移", "折叠区", "不再重复", "独立卡"):
            self.assertNotIn(term, SRC)

    def test_status_unified(self):
        self.assertNotIn('label="保存状态"', SRC)
        self.assertNotIn('label="状态信息"', SRC)
        self.assertGreaterEqual(SRC.count('label="保存结果"'), 3)

    def test_save_name_unified(self):
        self.assertEqual(SRC.count('label="保存名称"'), 3)

    def test_readonly_status_placeholders(self):
        blocks = re.findall(r'gr\.Textbox\(label="状态"[^)]*\)', SRC)
        self.assertGreaterEqual(len(blocks), 8)
        for b in blocks:
            self.assertIn('placeholder="待操作"', b)

    def test_save_result_placeholders(self):
        blocks = re.findall(r'gr\.Textbox\(label="保存结果"[^)]*\)', SRC)
        self.assertGreaterEqual(len(blocks), 3)
        for b in blocks:
            self.assertIn('placeholder="保存后显示"', b)

    def test_gallery_empty_note(self):
        self.assertIn("在「②设计 · ③梗元素设计」生成或选择元素后，缩略图会出现在这里。", SRC)

    def test_apply_buttons_unified(self):
        labels = re.findall(r'gr\.Button\("(✅ (?:采用|定稿)[^"]*)"', SRC)
        adopt = [t for t in labels if t.startswith("✅ 采用")]
        self.assertGreaterEqual(len(adopt), 4)
        for t in labels:
            self.assertTrue(t.startswith("✅ 采用") or t.startswith("✅ 定稿"), t)


if __name__ == "__main__":
    unittest.main()
