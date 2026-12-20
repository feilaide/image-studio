"""A5-2：功能答疑知识库 —— 条目质量 / 命中打分 / system 文本。"""

import unittest

from agent import kb


class KbEntriesTest(unittest.TestCase):
    def test_entries_size_and_quality(self):
        self.assertGreaterEqual(len(kb.KB_ENTRIES), 13)
        ids = [entry["id"] for entry in kb.KB_ENTRIES]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in kb.KB_ENTRIES:
            self.assertTrue(str(entry["q"]).strip())
            self.assertTrue(str(entry["a"]).strip())
            self.assertTrue(tuple(entry["keywords"]))
            self.assertLessEqual(len(entry["a"]), 120, entry["id"])
            text = entry["a"]
            for bad in ("【MOCK】", "TODO", "undefined"):
                self.assertNotIn(bad, text)


class KbAnswerTest(unittest.TestCase):
    def assertAnswer(self, question, *words):
        text = kb.answer(question)
        self.assertIsNotNone(text, question)
        for word in words:
            self.assertIn(word, text, f"{question} → {text}")

    def test_answer_modes(self):
        # 99 号：档位取消 → 问到轻量/彻底时答「不分档、只有一套标准渲染」
        self.assertAnswer("彻底和轻量差在哪", "不分档", "标准渲染", "画风", "背景")
        self.assertAnswer("彻底和轻量的区别", "不分档", "标准渲染", "画风", "背景")

    def test_answer_concept(self):
        self.assertAnswer("创意概念是什么", "创意", "作品名", "梗", "换个创意")
        self.assertAnswer("什么是标准渲染", "标准渲染", "主体")

    def test_answer_hards(self):
        self.assertAnswer("硬要求有哪些", "不改脸", "不加字", "保持构图", "多手多脚")

    def test_answer_dryrun_budget(self):
        self.assertAnswer("演练模式是什么意思", "不花钱", "不出网")
        self.assertAnswer("预算怎么算", "¥0.12")

    def test_answer_gongbi_beats_styles(self):
        text = kb.answer("国风工笔能做人像吗")
        self.assertIsNotNone(text)
        self.assertIn("工笔", text)
        self.assertIn("人像", text)
        self.assertTrue("不建议" in text or "不稳" in text, text)
        self.assertAnswer("有哪些风格", "水彩", "国风工笔", "电影感")

    def test_answer_memory_and_models(self):
        self.assertAnswer("创作记忆存哪里", "localStorage", "12")
        self.assertAnswer("用的什么模型", "Seedream", "GLM")

    def test_answer_unknown_is_none(self):
        self.assertIsNone(kb.answer("随便聊聊"))
        self.assertIsNone(kb.answer(""))
        self.assertIsNone(kb.answer("我想做风格化"))


class KbHelpersTest(unittest.TestCase):
    def test_normalize_strips_punctuation_and_fullwidth(self):
        self.assertEqual(kb.normalize(" 彻底，和 轻量？ "), "彻底和轻量")
        self.assertEqual(kb.normalize("ＡＢＣ"), "ABC")

    def test_prompt_block_has_all_entries(self):
        block = kb.prompt_block()
        for entry in kb.KB_ENTRIES:
            self.assertIn(entry["q"], block)
        self.assertIn("不知道就说不知道", block)


if __name__ == "__main__":
    unittest.main()
