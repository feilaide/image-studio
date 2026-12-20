"""A4-1 创作助手对话测试：全部离线，不调真实 API。"""

from __future__ import annotations

import unittest

from agent import chat


class SystemPromptTest(unittest.TestCase):
    def test_system_has_scenes_and_styles(self):
        text = chat.build_system_prompt()
        for word in ("风格化", "梗图", "水彩", "国风工笔"):
            self.assertIn(word, text)

    def test_system_has_weaknesses(self):
        text = chat.build_system_prompt()
        self.assertTrue("文字" in text or "工笔" in text)


class ReplyTest(unittest.TestCase):
    def test_reply_mock_style(self):
        text = chat.reply("我想做风格化", [], mock=True)
        self.assertTrue(text)
        self.assertNotIn("【MOCK】", text)
        self.assertTrue("生成计划" in text or "载入示例" in text)

    def test_reply_mock_fallback(self):
        self.assertIn("创作助手", chat.reply("随便聊聊", [], mock=True))

    def test_reply_exception_safe(self):
        def boom(system, user):
            raise RuntimeError("network down")

        text = chat.reply("我想做一张梗图", [], mock=False, chat_fn=boom)
        self.assertIn("表单", text)

    # A5-2：演练模式的功能问题先查本地知识库
    # 99 号：档位取消 → 问到轻量/彻底时答「不分档、只有一套标准渲染」
    def test_mock_reply_uses_kb(self):
        text = chat.reply("彻底和轻量差在哪", [], mock=True)
        self.assertIn("标准渲染", text)
        self.assertIn("画风", text)
        self.assertNotIn("你可以先试试这三个", text)

    def test_mock_reply_kb_more_entries(self):
        self.assertIn("不改脸", chat.reply("硬要求有哪些", [], mock=True))
        self.assertIn("不花钱", chat.reply("演练模式是什么意思", [], mock=True))
        self.assertIn("创意", chat.reply("创意概念是什么", [], mock=True))

    def test_system_prompt_has_kb(self):
        system = chat.build_system_prompt()
        self.assertIn("标准渲染", system)
        self.assertIn("创意概念", system)
        self.assertIn("没有「轻量 / 彻底」档位", system)
        self.assertIn("不改脸", system)
        self.assertIn("产品答疑知识库", system)


if __name__ == "__main__":
    unittest.main()
