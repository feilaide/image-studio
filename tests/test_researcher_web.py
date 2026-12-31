"""123 号：researcher 联网查梗（缓存 / 回退链 / format_card / ui 接线）。全部离线。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import director, researcher, ui  # noqa: E402

RESULTS = [
    {"title": "诸葛青 火球风绳", "snippet": "CD 极短", "url": "https://a.com/1", "date": "2026-12-30"},
    {"title": "玩家专门跪着", "snippet": "被压得没法打", "url": "https://b.com/2", "date": "2026-12-31"},
    {"title": "平A先手", "snippet": "帧数快", "url": "https://c.com/3", "date": ""},
]
CARD = {
    "title": "诸葛青超模梗",
    "gist": "火球风绳 CD 极短",
    "points": ["CD 短", "对手专门跪着"],
    "must_include": ["HUD 技能图标"],
    "captions": ["超模是吧"],
}


def chat_json(data=CARD):
    def fake(system, user):
        fake.user = user
        fake.system = system
        return json.dumps(data, ensure_ascii=False)

    return fake


class WebResearchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache = Path(self._tmp.name) / "cache"
        patcher = patch.object(researcher, "CACHE_DIR", self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)

    # 6
    def test_mock_never_searches(self):
        calls: list[str] = []

        def search(text):
            calls.append(text)
            return RESULTS

        self.assertEqual(researcher.research("今天天气不错", mock=True, search_fn=search), {})
        card = researcher.research("诸葛青 异人之下", mock=True, search_fn=search)
        self.assertEqual(card["source"], "lore")
        self.assertEqual(calls, [])

    # 7
    def test_web_card_from_results(self):
        chat = chat_json()
        card = researcher.research(
            "某个新梗",
            search_fn=lambda text: RESULTS,
            chat_fn=chat,
            today="2026-12-31",
        )
        self.assertEqual(card["source"], "web")
        self.assertEqual(card["sources"], [item["url"] for item in RESULTS])
        self.assertEqual(card["checked_at"], "2026-12-31")
        self.assertIn("今天是 2026-12-31", chat.user)
        self.assertIn("检索结果", chat.user)
        for item in RESULTS:
            self.assertIn(item["title"], chat.user)
        self.assertIn("网页检索结果", chat.system)

    # 8
    def test_force_web_paths(self):
        calls: list[str] = []

        def search(text):
            calls.append(text)
            return RESULTS

        card = researcher.research(
            "诸葛青 异人之下", search_fn=search, chat_fn=chat_json(), today="2026-12-31"
        )
        self.assertEqual(card["source"], "lore")
        self.assertEqual(calls, [])

        card = researcher.research(
            "诸葛青 异人之下",
            force_web=True,
            search_fn=search,
            chat_fn=chat_json(),
            today="2026-12-31",
        )
        self.assertEqual(card["source"], "web")

        chat = chat_json()
        card = researcher.research(
            "诸葛青 异人之下",
            force_web=True,
            search_fn=lambda text: [],
            chat_fn=chat,
            today="2026-12-31",
        )
        self.assertEqual(card["source"], "lore")
        self.assertFalse(hasattr(chat, "user"))

    # 9
    def test_llm_fallback_without_results(self):
        chat = chat_json()
        card = researcher.research(
            "今天天气不错", search_fn=lambda text: [], chat_fn=chat, today="2026-12-31"
        )
        self.assertEqual(card["source"], "llm")
        self.assertEqual(card["sources"], [])
        self.assertIn("用户说：今天天气不错", chat.user)

    # 10
    def test_cache_hits_and_expires(self):
        search_calls: list[str] = []
        chat_calls: list[int] = []

        def search(text):
            search_calls.append(text)
            return RESULTS

        def chat(system, user):
            chat_calls.append(1)
            return json.dumps(CARD, ensure_ascii=False)

        first = researcher.research("缓存新梗", search_fn=search, chat_fn=chat, today="2026-12-31")
        self.assertEqual(first["source"], "web")
        self.assertEqual(len(search_calls), 1)

        second = researcher.research(
            "缓存新梗", search_fn=search, chat_fn=chat, today="2026-12-31"
        )
        self.assertTrue(second.get("cached"))
        self.assertEqual(len(search_calls), 1)
        self.assertEqual(len(chat_calls), 1)

        files = list(self.cache.glob("*.json"))
        self.assertEqual(len(files), 1)
        data = json.loads(files[0].read_text(encoding="utf-8"))
        data["date"] = "2026-12-21"  # 10 天前 → 过期
        files[0].write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        third = researcher.research(
            "缓存新梗", search_fn=search, chat_fn=chat, today="2026-12-31"
        )
        self.assertEqual(len(search_calls), 2)
        self.assertNotIn("cached", third)

    # 11
    def test_format_card_source_line(self):
        text = researcher.format_card(
            {
                "title": "诸葛青超模梗",
                "source": "web",
                "sources": ["https://a.com/1", "https://b.com/2"],
                "checked_at": "2026-12-31",
            }
        )
        self.assertIn("来源（联网检索", text)
        self.assertIn("a.com", text)
        lore = researcher.research("诸葛青 异人之下", mock=True)
        self.assertNotIn("来源（联网检索", researcher.format_card(lore))


class UiWiringTest(unittest.TestCase):
    # 12
    def test_force_web_only_for_meme(self):
        calls: list[dict] = []

        def fake_research(text, **kwargs):
            calls.append(kwargs)
            return {}

        with patch("agent.ui.researcher.research", side_effect=fake_research):
            ui._brief_from_intent(
                director.Intent(action="create", scenario="meme", goal="做个梗图"), "", mock=True
            )
            ui._brief_from_intent(
                director.Intent(action="create", scenario="create", goal="做一张海报"), "", mock=True
            )

        self.assertEqual(len(calls), 2)
        self.assertIs(calls[0]["force_web"], True)
        self.assertIs(calls[1]["force_web"], False)


if __name__ == "__main__":
    unittest.main()
