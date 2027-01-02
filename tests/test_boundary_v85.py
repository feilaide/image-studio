"""v85-135：能力边界话术 —— 系统提示词补【产品真实能力 / 做不到的事 / 回答格式】，知识库补 online / assets。零联网。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from agent import chat, kb


class TestSystemPromptV85(unittest.TestCase):
    """真实模式对话模型的 system 里必须写清「产品真有什么、做不到什么、超边界怎么答」。"""

    @classmethod
    def setUpClass(cls):
        # 只拼一次（build_system_prompt 首次会连带 import agent.ui，比较重）
        cls.prompt = chat.build_system_prompt()

    def test_three_new_blocks(self):
        for head in ("【产品真实能力", "【做不到的事", "【超边界请求的回答格式】"):
            self.assertIn(head, self.prompt)

    def test_real_abilities_tokens(self):
        for token in ("元素角色库", "创作工坊", "风格库", "作品库", "🛠 手动调试", "上传定妆图"):
            self.assertIn(token, self.prompt)

    def test_boundary_tokens(self):
        for token in ("不能自动批量入库", "下载视频", "不能生成视频"):
            self.assertIn(token, self.prompt)

    def test_online_collect_is_stated(self):
        # 138 号起：能联网找图给候选、点名才入库（不再是「不能联网搜图」）
        for token in ("联网找图", "点名", "🌐 联网找图"):
            self.assertIn(token, self.prompt)
        self.assertNotIn("不能联网搜图", self.prompt)

    def test_online_meme_is_stated(self):
        # 梗图场景真实模式会联网查文字资料（旧口径「本产品不出网」是错的）
        self.assertIn("联网查", self.prompt)
        self.assertIn("不下载图片", self.prompt)

    def test_no_false_claim(self):
        # 不许出现「没有『元素角色库』」这类反事实的孤句
        self.assertNotIn("没有「元素角色库」", self.prompt)
        self.assertNotIn("没有元素角色库", self.prompt)

    def test_kb_block_still_there(self):
        self.assertIn("【产品答疑知识库", self.prompt)
        self.assertIn("不知道就说不知道", self.prompt)

    def test_block_order(self):
        """能力/边界两块要在知识库块之前（模型先看能力再查答疑）。"""
        self.assertLess(self.prompt.index("【产品真实能力"),
                        self.prompt.index("【产品答疑知识库"))
        self.assertLess(self.prompt.index("【做不到的事"),
                        self.prompt.index("【产品答疑知识库"))


class TestKbV85(unittest.TestCase):
    """知识库：meme_hot 改口径 + 新增 online / assets。"""

    def test_online_entry(self):
        text = kb.answer("能联网吗？能帮我上网找图吗")
        self.assertIsNotNone(text)
        self.assertIn("联网搜图给候选", text)
        self.assertIn("元素角色库", text)

    def test_assets_entry(self):
        text = kb.answer("元素角色库在哪")
        self.assertIsNotNone(text)
        self.assertTrue("资产" in text or "导入元素" in text, text)
        self.assertIn("定妆图", text)

    def test_meme_hot_online_wording(self):
        text = kb.answer("梗图和热点库怎么用")
        self.assertIsNotNone(text)
        self.assertIn("联网查", text)
        self.assertIn("不下图", text)
        self.assertNotIn("不联网抓", text)

    def test_collect_sentence_hits_online(self):
        text = kb.answer("帮我收集一下网络热门梗图永雏塔菲的一些形象图放到元素角色库里")
        self.assertIsNotNone(text)
        self.assertIn("联网搜图", text)

    def test_unknown_still_none(self):
        self.assertIsNone(kb.answer("随便聊聊"))
        self.assertIsNone(kb.answer("我想做风格化"))

    def test_entry_lengths(self):
        for entry in kb.KB_ENTRIES:
            self.assertLessEqual(len(entry["a"]), 120, entry["id"])


class TestMockReplyV85(unittest.TestCase):

    def test_mock_answers_online(self):
        text = chat.reply("能联网吗", [], mock=True)
        self.assertIn("联网搜图", text)
        self.assertIn("元素角色库", text)

    def test_scene_help_meme(self):
        self.assertIn("联网查梗", chat.SCENES_HELP["梗图"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
