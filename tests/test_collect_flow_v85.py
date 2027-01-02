"""v85-138：助手侧联网找图（解析 → 候选 → 点名入库）。全离线：注入假搜索 / 临时目录。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from agent import collect, ui
from modules import elements, meme

SCENE = "梗图"
REQUEST = "帮我收集一下网络热门梗图永雏塔菲的一些形象图放到元素角色库里"


def _make_jpg(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    Image.new("RGB", (20, 20), (180, 140, 100)).save(path, "JPEG")
    return path


class TestParseRequest(unittest.TestCase):

    def test_collect_request(self):
        got = collect.parse_collect_request(REQUEST)
        self.assertIsNotNone(got)
        self.assertIn("永雏塔菲", got["query"])
        self.assertEqual(got["kind"], "元素")

    def test_not_a_request(self):
        self.assertIsNone(collect.parse_collect_request("做一张水彩头像"))

    def test_role_kind(self):
        got = collect.parse_collect_request("帮我找几张柯基的图存进角色库")
        self.assertIsNotNone(got)
        self.assertEqual(got["kind"], "角色")
        self.assertIn("柯基", got["query"])

    def test_store_as_role_with_name(self):
        # 豆包验收补：请求句里直接说「存为角色，名字叫 X」也要命中，名字不能取成「角色」
        got = collect.parse_collect_request("帮我找几张永雏塔菲的图存为角色，名字叫 塔菲")
        self.assertIsNotNone(got)
        self.assertEqual(got["kind"], "角色")
        self.assertEqual(got["name"], "塔菲")
        self.assertEqual(got["query"], "永雏塔菲")

    def test_store_as_element_name_not_kind(self):
        got = collect.parse_collect_request("帮我找几张永雏塔菲的图放到元素角色库里，存为元素")
        self.assertIsNotNone(got)
        self.assertEqual(got["kind"], "元素")
        self.assertEqual(got["query"], "永雏塔菲")
        self.assertNotIn("元素", got["name"])


class TestParsePick(unittest.TestCase):

    def test_single(self):
        self.assertEqual(
            collect.parse_collect_pick("第2张，存为永雏塔菲", 6),
            {"indices": [1], "name": "永雏塔菲", "kind": None},
        )

    def test_multi_with_kind(self):
        got = collect.parse_collect_pick("1、3 都要，存为元素，名字 塔菲", 6)
        self.assertEqual(got["indices"], [0, 2])
        self.assertEqual(got["kind"], "元素")
        self.assertEqual(got["name"], "塔菲")

    def test_all(self):
        got = collect.parse_collect_pick("都要，存为元素", 3)
        self.assertEqual(got["indices"], [0, 1, 2])

    def test_not_a_pick(self):
        self.assertIsNone(collect.parse_collect_pick("再暖一点", 6))

    def test_out_of_range(self):
        got = collect.parse_collect_pick("第9张，存为 塔菲", 6)
        self.assertEqual(got["indices"], [])
        self.assertIn("1–6", got["error"])


class TestCandidatesText(unittest.TestCase):

    def test_lines(self):
        text = collect.candidates_text(
            "永雏塔菲",
            [{"title": "图一", "purl": "https://p/1"}, {"title": "", "purl": ""}],
        )
        self.assertIn("我找到 2 张候选", text)
        self.assertIn("第 1 张：图一（来源：https://p/1）", text)
        self.assertIn("第 2 张：未命名（来源：网络）", text)
        self.assertIn("存为", text)
        self.assertIn("元素角色库", text)


class TestSavePicked(unittest.TestCase):

    def test_role_single(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            img = _make_jpg(box, "a.jpg")
            chars = box / "characters"
            with patch.object(meme, "CHAR_DIR", chars):
                saved, fails = collect.save_picked(
                    [{"path": str(img), "purl": "https://p/1"}], [0], "塔菲", "角色", query="塔菲"
                )
            self.assertEqual(saved, ["塔菲"])
            self.assertEqual(fails, [])
            self.assertTrue((chars / "塔菲.jpg").exists())

    def test_role_multi_keeps_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            p1, p2 = _make_jpg(box, "a.jpg"), _make_jpg(box, "b.jpg")
            chars = box / "characters"
            with patch.object(meme, "CHAR_DIR", chars):
                saved, fails = collect.save_picked(
                    [{"path": str(p1)}, {"path": str(p2)}], [0, 1], "塔菲", "角色"
                )
            self.assertEqual(saved, ["塔菲"])
            self.assertTrue(any("只能一张" in note for note in fails), fails)
            self.assertFalse((chars / "塔菲_2.jpg").exists())

    def test_elements_numbered(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            p1, p2 = _make_jpg(box, "a.jpg"), _make_jpg(box, "b.jpg")
            elem_dir = box / "elements"
            db = elem_dir / ".db.json"
            with patch.object(elements, "ELEM_DIR", elem_dir), \
                    patch.object(elements, "DB_PATH", db):
                saved, fails = collect.save_picked(
                    [{"path": str(p1), "purl": "https://p/1"},
                     {"path": str(p2), "purl": "https://p/2"}],
                    [0, 1], "塔菲", "元素", query="永雏塔菲",
                )
                self.assertEqual(saved, ["塔菲_1", "塔菲_2"])
                self.assertEqual(fails, [])
                rows = {e["name"]: e for e in elements.list_elements()}
                self.assertEqual(rows["塔菲_1"]["source"], "https://p/1")
                self.assertIn("永雏塔菲", rows["塔菲_2"]["description"])

    def test_broken_file_in_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            bad = box / "bad.jpg"
            bad.write_bytes(b"not an image")
            elem_dir = box / "elements"
            with patch.object(elements, "ELEM_DIR", elem_dir), \
                    patch.object(elements, "DB_PATH", elem_dir / ".db.json"):
                saved, fails = collect.save_picked([{"path": str(bad)}], [0], "塔菲", "元素")
            self.assertEqual(saved, [])
            self.assertTrue(fails)


class TestChatFlow(unittest.TestCase):
    """对话层：mock 不出网；真实分支注入假搜索（不联网、不调 LLM）。"""

    def _collector(self, box: Path):
        p1 = _make_jpg(box, "a.jpg")
        p2 = _make_jpg(box, "b.jpg")

        def fake(query, *, work_dir, limit=6):
            return [
                {"path": str(p1), "title": "塔菲 1", "purl": "https://src/1", "murl": "https://x/1.jpg"},
                {"path": str(p2), "title": "塔菲 2", "purl": "https://src/2", "murl": "https://x/2.jpg"},
            ]

        return fake

    def test_mock_does_not_go_online(self):
        out = ui._on_chat(REQUEST, [], SCENE, True, None, {})
        self.assertEqual(len(out), 11)
        last = out[0][-1]
        self.assertEqual(last["role"], "assistant")
        self.assertIn("演练模式", last["content"])
        self.assertIn("🌐 联网找图", last["content"])

    def test_real_branch_gives_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            with patch.object(collect, "WEBIMG_DIR", box / "_webimg"), \
                    patch.object(collect, "COLLECT_FN", self._collector(box)):
                out = ui._on_chat(REQUEST, [], SCENE, False, None, {})
            self.assertEqual(len(out), 11)
            content = out[0][-1]["content"]
            self.assertIsInstance(content, list)
            self.assertEqual(content[0]["type"], "text")
            self.assertIn("我找到 2 张候选", content[0]["text"])
            self.assertIn("第 1 张", content[0]["text"])
            self.assertIn("第 2 张", content[0]["text"])
            images = [part for part in content if part.get("type") == "image"]
            self.assertEqual(len(images), 2)
            for part in images:
                self.assertTrue(Path(part["path"]).exists())
            state = out[4]
            self.assertEqual(len(state["collect"]["items"]), 2)
            self.assertEqual(state["collect"]["query"], "永雏塔菲")

    def test_pick_as_character(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            chars = box / "characters"
            with patch.object(collect, "WEBIMG_DIR", box / "_webimg"), \
                    patch.object(collect, "COLLECT_FN", self._collector(box)):
                first = ui._on_chat(REQUEST, [], SCENE, False, None, {})
            state = first[4]
            with patch.object(meme, "CHAR_DIR", chars):
                second = ui._on_chat("第2张，存为角色，名字 塔菲", [], SCENE, False, None, state)
            self.assertEqual(len(second), 11)
            reply = second[0][-1]["content"]
            self.assertIn("已存为角色", reply)
            self.assertIn("塔菲", reply)
            self.assertTrue((chars / "塔菲.jpg").exists())
            self.assertNotIn("collect", second[4])

    def test_pick_as_elements(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            elem_dir = box / "elements"
            with patch.object(collect, "WEBIMG_DIR", box / "_webimg"), \
                    patch.object(collect, "COLLECT_FN", self._collector(box)):
                first = ui._on_chat(REQUEST, [], SCENE, False, None, {})
            state = first[4]
            with patch.object(elements, "ELEM_DIR", elem_dir), \
                    patch.object(elements, "DB_PATH", elem_dir / ".db.json"):
                second = ui._on_chat("1、2 存为元素，名字 塔菲", [], SCENE, False, None, state)
                names = {e["name"] for e in elements.list_elements()}
                reply = second[0][-1]["content"]
                self.assertIn("已导入元素", reply)
                self.assertEqual(names, {"塔菲_1", "塔菲_2"})
                rows = {e["name"]: e for e in elements.list_elements()}
                self.assertTrue(rows["塔菲_1"]["source"])

    def test_no_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            with patch.object(collect, "WEBIMG_DIR", box / "_webimg"), \
                    patch.object(collect, "COLLECT_FN", lambda *a, **k: []):
                out = ui._on_chat(REQUEST, [], SCENE, False, None, {})
            self.assertIn("没搜到候选", out[0][-1]["content"])

    def test_pick_without_candidates_is_normal_chat(self):
        # 没有候选时「第 2 张」不该被当成入库（mock=True：走规则，不调模型）
        out = ui._on_chat("第2张，存为 塔菲", [], SCENE, True, None, {})
        self.assertEqual(len(out), 11)
        self.assertNotIn("已导入元素", str(out[0][-1]["content"]))
        self.assertNotIn("没存进去", str(out[0][-1]["content"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
