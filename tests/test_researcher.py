"""109 号：梗百科 / 梗研究（离线）测试：零网络、零 API。"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from agent import researcher


class LoreLoadTest(unittest.TestCase):
    def test_entries_complete(self):
        entries = researcher.load_lore()
        self.assertEqual(len(entries), 3)
        for entry in entries:
            for key in ("id", "title", "aliases", "gist", "points", "visual_symbols", "captions", "sources"):
                self.assertIn(key, entry, f"{entry.get('id')} 缺 {key}")
                self.assertTrue(entry[key], f"{entry.get('id')} 的 {key} 为空")
            self.assertGreaterEqual(len(entry["aliases"]), 2)
            for alias in entry["aliases"]:
                self.assertGreaterEqual(len(str(alias)), 2, alias)

    def test_missing_file_returns_empty(self):
        self.assertEqual(researcher.load_lore(researcher.PROJECT_ROOT / "data" / "nope.json"), [])


class MatchTest(unittest.TestCase):
    def test_yiren(self):
        hits = researcher.match_lore("异人之下 PC 开服，被诸葛青打到神志不清，做个梗图")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], "yiren_zhugeqing")

    def test_fanren(self):
        hits = researcher.match_lore("凡人修仙传 边界大战 韩立 银月")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], "fanren_bianjie")

    def test_mieba(self):
        hits = researcher.match_lore("灭霸和小浣熊以及扎啤梗挺火的")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], "meme_mieba_zhapi")

    def test_unrelated(self):
        self.assertEqual(researcher.match_lore("今天天气不错，帮我做张壁纸"), [])


class ResearchTest(unittest.TestCase):
    def test_short_prompt_gets_card(self):
        card = researcher.research("灭霸 小浣熊 扎啤", mock=True)
        self.assertTrue(card)
        self.assertEqual(card["source"], "lore")
        must = "、".join(card["must_include"])
        self.assertIn("小浣熊", must)
        self.assertIn("扎啤", must)
        self.assertGreaterEqual(len(card["captions"]), 3)

    def test_miss_returns_empty(self):
        self.assertEqual(researcher.research("今天天气不错", mock=True), {})
        # 真实模式但模型返回 None（没配 key / 失败）→ 空卡，不抛
        # 123 号：web=False 强制不走联网检索，只测「模型凭记忆」这条回退
        with patch.object(researcher.ark_chat, "call_ark_chat", return_value=None):
            self.assertEqual(researcher.research("今天天气不错", web=False), {})

    def test_llm_path(self):
        payload = json.dumps(
            {
                "title": "某新梗",
                "gist": "一句话解释",
                "points": ["要素一", "要素二"],
                "must_include": ["锚点A"],
                "captions": ["字幕一", "字幕二"],
            },
            ensure_ascii=False,
        )
        card = researcher.research(
            "今天天气不错", chat_fn=lambda system, user: f"```json\n{payload}\n```", web=False
        )
        self.assertEqual(card["source"], "llm")
        self.assertEqual(card["title"], "某新梗")
        self.assertEqual(card["must_include"], ["锚点A"])

    def test_llm_garbage_or_error(self):
        self.assertEqual(
            researcher.research("今天天气不错", chat_fn=lambda s, u: "不是 JSON", web=False), {}
        )

        def boom(system, user):
            raise RuntimeError("超时")

        self.assertEqual(researcher.research("今天天气不错", chat_fn=boom, web=False), {})


class FormatTest(unittest.TestCase):
    def test_format_card(self):
        card = researcher.research("凡人修仙传 边界大战 韩立", mock=True)
        text = researcher.format_card(card)
        self.assertIn("我理解的梗", text)
        self.assertIn("《", text)
        self.assertIn(card["title"], text)
        self.assertIn("字幕备选", text)
        self.assertEqual(researcher.format_card({}), "")


if __name__ == "__main__":
    unittest.main()
