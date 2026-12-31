"""123 号：Bing 中文搜索结果解析（纯离线，patch requests.get）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import web_search  # noqa: E402

PAGE = """
<html><body><ol id="b_results">
<li class="b_algo"><h2><a href="https://example.com/a">诸葛青 火球 风绳 机制</a></h2>
  <div class="b_caption"><p>玩家吐槽火球和风绳 <b>CD</b> 极短，对手专门跪着。</p>
  <cite>example.com</cite></div></li>
<li class="b_algo"><h2><a href="https://example.com/b">异人之下 平A先手</a></h2>
  <p>平A 帧数快，总能先手。</p><span class="news_dt">2026-12-30</span></li>
</ol></body></html>
"""

JUMP_PAGE = (
    '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=a1'
    "aHR0cHM6Ly9leGFtcGxlLmNvbS9wYWdl&ntb=1\">跳转标题</a></h2><p>摘要</p></li>"
)


def fake_response(status=200, text=""):
    return SimpleNamespace(status_code=status, text=text)


class ParseTest(unittest.TestCase):
    def test_basic_parse(self):
        rows = web_search.parse_results(PAGE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["title"], "诸葛青 火球 风绳 机制")
        self.assertEqual(rows[0]["url"], "https://example.com/a")
        self.assertIn("对手专门跪着", rows[0]["snippet"])
        self.assertNotIn("<b>", rows[0]["snippet"])
        self.assertIn("<", PAGE)  # 原文有标签，解析后不该残留
        self.assertNotIn("<", rows[0]["title"])
        self.assertEqual(rows[1]["date"], "2026-12-30")
        self.assertEqual(rows[1]["snippet"], "平A 帧数快，总能先手。")

    def test_dedup(self):
        page = PAGE.replace("https://example.com/b", "https://example.com/a")
        rows = web_search.parse_results(page)
        self.assertEqual(len(rows), 1)

    def test_max_results(self):
        self.assertEqual(len(web_search.parse_results(PAGE, max_results=1)), 1)

    def test_bing_jump_link_unwrapped(self):
        rows = web_search.parse_results(JUMP_PAGE)
        self.assertEqual(rows[0]["url"], "https://example.com/page")


class SearchWebTest(unittest.TestCase):
    def test_ok(self):
        with patch.object(web_search.requests, "get", return_value=fake_response(200, PAGE)) as get:
            rows = web_search.search_web("诸葛青", max_results=2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(get.called)
        kwargs = get.call_args.kwargs
        self.assertEqual(kwargs["params"]["q"], "诸葛青")
        self.assertIn("zh-CN", kwargs["headers"]["Accept-Language"])

    def test_exception_returns_empty(self):
        with patch.object(web_search.requests, "get", side_effect=RuntimeError("断网")):
            self.assertEqual(web_search.search_web("x"), [])

    def test_500_returns_empty(self):
        with patch.object(web_search.requests, "get", return_value=fake_response(500, PAGE)):
            self.assertEqual(web_search.search_web("x"), [])

    def test_empty_page_returns_empty(self):
        with patch.object(web_search.requests, "get", return_value=fake_response(200, "")):
            self.assertEqual(web_search.search_web("x"), [])

    def test_blank_query(self):
        with patch.object(web_search.requests, "get") as get:
            self.assertEqual(web_search.search_web("   "), [])
        self.assertEqual(get.call_count, 0)


if __name__ == "__main__":
    unittest.main()
