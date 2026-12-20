"""A2-3a 热点后端测试：全部用 fixture，不读真实 data/meme_db.json（除网络隔离那条）。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from agent import hotspot

ROWS = [
    {
        "id": "a1",
        "event": "GEN vs BLG",
        "source": "B站",
        "style": "水彩",
        "meme_point": "萌宠对峙",
        "role": "两只猫",
        "scene": "电竞舞台",
        "elements": [{"name": "键盘"}, "耳机"],
        "research_brief": {"confidence": "high", "summary": "很长的调研文本"},
        "hot_value": "1200",
        "updated_at": "2026-12-12T10:00:00",
    },
    {
        "id": "a2",
        "event": "卡皮巴拉泡温泉",
        "source": "抖音",
        "style": "电影感",
        "hot_value": 300,
        "updated_at": "2026-12-11T10:00:00",
    },
    {
        "id": "a3",
        "event": "   ",
        "source": "百度",
        "hot_value": 9999,
        "updated_at": "2026-12-13T10:00:00",
    },
]


def fake_loader():
    return [dict(row) for row in ROWS]


class LoadTest(unittest.TestCase):
    def test_load_candidates_sorts_and_limits(self):
        items = hotspot.load_candidates(limit=10, loader=fake_loader)
        self.assertEqual([item["id"] for item in items], ["a1", "a2"])

        one = hotspot.load_candidates(limit=1, loader=fake_loader)
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0]["id"], "a1")

    def test_load_candidates_empty(self):
        self.assertEqual(hotspot.load_candidates(loader=lambda: []), [])

    def test_skips_blank_event(self):
        items = hotspot.load_candidates(loader=fake_loader)
        self.assertNotIn("a3", [item["id"] for item in items])
        for item in items:
            self.assertTrue(item["event"].strip())

    def test_normalize_fields(self):
        item = hotspot.normalize(ROWS[0])
        self.assertEqual(item["elements"], ["键盘", "耳机"])
        self.assertEqual(item["hot_value"], 1200)
        self.assertEqual(item["confidence"], "high")
        self.assertIsInstance(item["research_brief"], dict)

        bad = hotspot.normalize({"event": "x", "hot_value": "abc", "elements": "键盘"})
        self.assertEqual(bad["hot_value"], 0)
        self.assertEqual(bad["elements"], [])

    def test_get_candidate_found_and_missing(self):
        found = hotspot.get_candidate("a2", loader=fake_loader)
        self.assertIsNotNone(found)
        self.assertEqual(found["event"], "卡皮巴拉泡温泉")
        self.assertIsNone(hotspot.get_candidate("nope", loader=fake_loader))


class PromptTest(unittest.TestCase):
    def test_prompt_block_contains_core_fields(self):
        block = hotspot.to_prompt_block(hotspot.normalize(ROWS[0]))
        for piece in ("热点事件：GEN vs BLG", "来源：B站", "梗点：萌宠对峙", "主角：两只猫", "场景：电竞舞台"):
            self.assertIn(piece, block)
        self.assertIn("元素：键盘、耳机", block)

    def test_prompt_block_truncates(self):
        block = hotspot.to_prompt_block(hotspot.normalize(ROWS[0]), max_chars=40)
        self.assertLessEqual(len(block), 40)
        self.assertTrue(block.endswith("…"))

    def test_prompt_block_query_only(self):
        block = hotspot.to_prompt_block({"enabled": True, "query": "AI 绘画"})
        self.assertIn("热点关键词：AI 绘画", block)
        self.assertEqual(hotspot.to_prompt_block({}), "")

    def test_to_goal_and_label(self):
        item = hotspot.normalize(ROWS[0])
        goal = hotspot.to_goal(item)
        self.assertIn("GEN vs BLG", goal)
        self.assertIn("水彩", goal)

        text = hotspot.label(item)
        self.assertIn("GEN vs BLG", text)
        self.assertIn("B站", text)


class SafeTest(unittest.TestCase):
    def test_is_safe_blocks_category_words(self):
        for word in ("政治人物", "敏感事件", "色情", "暴力"):
            self.assertFalse(hotspot.is_safe({"event": word}))

    def test_is_safe_allows_normal_topic(self):
        self.assertTrue(hotspot.is_safe({"event": "游戏版本更新", "source": "B站热榜"}))
        self.assertFalse(hotspot.is_safe(None))
        self.assertFalse(hotspot.is_safe({}))

    def test_load_candidates_filters_unsafe(self):
        rows = [
            {"id": "ok", "event": "游戏版本更新", "source": "B站热榜", "hot_value": 10},
            {"id": "bad", "event": "政治人物", "source": "百度", "hot_value": 9999},
        ]
        items = hotspot.load_candidates(limit=10, loader=lambda: rows)
        self.assertEqual([item["id"] for item in items], ["ok"])


class SafeFilterTest(unittest.TestCase):
    def test_is_safe_blocks_political_process_terms(self):
        self.assertFalse(hotspot.is_safe({"event": "某政治人物抵达北京"}))
        self.assertFalse(hotspot.is_safe({"event": "外交会谈"}))
        self.assertFalse(hotspot.is_safe({"event": "总统选举"}))

    def test_is_safe_allows_normal_topics(self):
        self.assertTrue(hotspot.is_safe({"event": "游戏版本更新", "source": "B站热榜"}))
        self.assertTrue(hotspot.is_safe({"event": "北京环球影城新园区", "source": "抖音热榜"}))
        self.assertTrue(hotspot.is_safe({"event": "宠物搞笑合集", "source": "B站热榜"}))

    def test_real_db_filters_known_political_terms(self):
        from modules import trending

        rows = trending.load_db()
        safe = [row for row in rows if hotspot.is_safe(row)]
        print("raw", len(rows), "safe", len(safe), "filtered", len(rows) - len(safe))

        watch = (
            "政治", "政府", "主席", "总统", "首相", "外交", "访问", "会见", "会谈",
            "选举", "就职", "国会", "人大", "政协", "国务院", "联合国", "峰会",
            "书记", "部长", "市长", "省长", "抵达北京", "访华", "抵京",
        )
        for candidate in hotspot.load_candidates(limit=hotspot.MAX_LIMIT):
            for word in watch:
                self.assertNotIn(word, candidate["event"])


class DirectionTest(unittest.TestCase):
    def test_suggest_directions_returns_three(self):
        item = hotspot.normalize(ROWS[0])
        directions = hotspot.suggest_directions(item)

        self.assertEqual(len(directions), 3)
        self.assertEqual([d["id"] for d in directions], ["faithful", "contrast", "poster"])
        labels = [d["label"] for d in directions]
        self.assertEqual(len(set(labels)), 3)
        for direction in directions:
            self.assertIn("GEN vs BLG", direction["goal"])
            self.assertTrue(direction["extra"].strip())

    def test_suggest_directions_rejects_unsafe(self):
        self.assertEqual(hotspot.suggest_directions({"event": "政治人物"}), [])

    def test_suggest_directions_degrades_without_fields(self):
        directions = hotspot.suggest_directions({"event": "游戏版本更新"})

        self.assertEqual(len(directions), 3)
        for direction in directions:
            self.assertIn("游戏版本更新", direction["goal"])
            self.assertTrue(direction["extra"].strip())


class NetworkIsolationTest(unittest.TestCase):
    def test_default_loader_no_network(self):
        with patch("modules.trending.fetch_and_update", side_effect=AssertionError("不许联网")):
            with patch("modules.trending.fetch_hotspots", side_effect=AssertionError("不许联网")):
                items = hotspot.load_candidates(limit=5)
        self.assertIsInstance(items, list)


if __name__ == "__main__":
    unittest.main()
