"""113 号：组图看全 / 记住整组 / 对话改第 N 张字幕。零联网，全部 mock + 临时目录。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent import series_director, ui
from agent.contracts import Brief
from agent.runtime import AgentRuntime


class ParseShotEditTest(unittest.TestCase):
    def test_caption_samples(self):
        self.assertEqual(
            series_director.parse_shot_edit("第2张字幕改成：银月：可爱但危险"),
            {"index": 2, "action": "caption", "value": "银月：可爱但危险"},
        )
        self.assertEqual(
            series_director.parse_shot_edit("第二张字幕改成「这个二五仔有点可爱」"),
            {"index": 2, "action": "caption", "value": "这个二五仔有点可爱"},
        )
        self.assertEqual(
            series_director.parse_shot_edit("第 2 张的字幕换成 韩立名震天南"),
            {"index": 2, "action": "caption", "value": "韩立名震天南"},
        )
        # 没有「改成」：取「第 N 张」之后的剩余文字，删掉「字幕」等词
        self.assertEqual(
            series_director.parse_shot_edit("第2张字幕 韩立名震天南"),
            {"index": 2, "action": "caption", "value": "韩立名震天南"},
        )

    def test_redraw_samples(self):
        self.assertEqual(
            series_director.parse_shot_edit("重画第 2 张，银月换成偷瞄的表情"),
            {"index": 2, "action": "redraw", "value": "银月换成偷瞄的表情"},
        )
        self.assertEqual(
            series_director.parse_shot_edit("第3张重画"),
            {"index": 3, "action": "redraw", "value": ""},
        )

    def test_none_samples(self):
        self.assertIsNone(series_director.parse_shot_edit("帮我做一组3张16:9的凡人修仙传"))
        self.assertIsNone(series_director.parse_shot_edit("第2张不错"))
        self.assertIsNone(series_director.parse_shot_edit("把这张图改成水彩"))

    def test_empty_caption_value(self):
        self.assertEqual(
            series_director.parse_shot_edit("第2张字幕改成："),
            {"index": 2, "action": "caption", "value": ""},
        )

    def test_caption_value_may_contain_redraw_words(self):
        # 字幕内容里带「重画」不能把改字幕误判成重画（114 验收发现）
        self.assertEqual(
            series_director.parse_shot_edit("第2张字幕改成：重画后的新字幕"),
            {"index": 2, "action": "caption", "value": "重画后的新字幕"},
        )
        self.assertEqual(
            series_director.parse_shot_edit("第2张字幕 重画版"),
            {"index": 2, "action": "caption", "value": "重画版"},
        )
        # 重画词在字幕词前面 → 仍按重画走
        self.assertEqual(
            series_director.parse_shot_edit("重画第2张，字幕改成：韩立稳"),
            {"index": 2, "action": "redraw", "value": "字幕改成：韩立稳"},
        )


class SeriesRawTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _runtime(self) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
        )

    def _brief(self, shots: list[dict]) -> Brief:
        return Brief(
            goal="凡人修仙传边界大战",
            scenario="create",
            max_images=3,
            budget_cny=1.0,
            max_seconds=300,
            shots=shots,
        )

    def test_raw_kept_for_captioned_shots(self):
        summary = self._runtime().run(
            self._brief(
                [
                    {"title": "封面", "visual": "韩立立于法阵", "caption": "名震天南"},
                    {"title": "对峙", "visual": "银月偷瞄", "caption": "这个二五仔"},
                ]
            )
        )
        self.assertEqual(summary["status"], "done")
        for row in summary["shots"]:
            self.assertTrue(row["raw"])
            self.assertTrue(Path(row["raw"]).is_file())
            self.assertNotEqual(row["raw"], row["image"])
            self.assertEqual(row["caption_style"], "subtitle")

        first, second = summary["shots"]
        with Image.open(first["raw"]) as raw, Image.open(first["image"]) as out:
            self.assertNotEqual(
                np.asarray(raw.convert("RGB")).tobytes(),
                np.asarray(out.convert("RGB")).tobytes(),
            )

    def test_raw_equals_image_without_caption(self):
        summary = self._runtime().run(
            self._brief(
                [
                    {"title": "封面", "visual": "韩立立于法阵"},
                    {"title": "对峙", "visual": "银月偷瞄"},
                ]
            )
        )
        self.assertEqual(summary["status"], "done")
        for row in summary["shots"]:
            self.assertEqual(row["raw"], row["image"])


class ChatSeriesFlowTest(unittest.TestCase):
    TEXT = "帮我做一组3张16:9的凡人修仙传边界大战宣传图"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        image = self.tmp / "src.png"
        rng = np.random.default_rng(6)
        Image.fromarray(
            rng.integers(0, 256, (256, 256, 3), dtype=np.uint8), "RGB"
        ).save(image)
        self.image = image

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def _history(self) -> list:
        return []

    def _make_series_state(self) -> tuple[list, dict]:
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(self.TEXT, [], ui.SCENE_STYLE, True, None, None)
            history, state = out[0], out[4]
            history, _, _, state = ui._on_go(history, state)
        return history, state

    def test_go_shows_all_and_remembers(self):
        history, state = self._make_series_state()

        groups = [
            item
            for item in history
            if isinstance(item.get("content"), list)
            and any(part.get("type") == "image" for part in item["content"])
        ]
        self.assertTrue(groups)
        self.assertEqual(len(groups[-1]["content"]), 3)
        self.assertIn("第 2 张字幕改成", str(history[-1]["content"]))
        self.assertEqual(len(state["finals"]), 3)
        for path in state["finals"]:
            self.assertTrue(Path(path).is_file())
        self.assertEqual(len(state["shots"]), 3)
        self.assertEqual(state["lore"]["id"], "fanren_bianjie")

    def test_single_image_flow_unchanged(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("把这张图改成水彩", [], ui.SCENE_STYLE, True, str(self.image), None)
            history, _, _, state = ui._on_go(out[0], out[4])

        groups = [
            item
            for item in history
            if isinstance(item.get("content"), list)
            and any(part.get("type") == "image" for part in item["content"])
        ]
        self.assertEqual(len(groups[-1]["content"]), 1)
        self.assertIn("再暖一点", str(history[-1]["content"]))

    def test_edit_caption_rewrites_only_that_shot(self):
        history, state = self._make_series_state()
        before_first = Path(state["finals"][0]).read_bytes()
        before_second = Path(state["finals"][1]).read_bytes()
        lore_before = dict(state["lore"])
        finals_before = list(state["finals"])

        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(
                "第2张字幕改成：这个二五仔有点可爱", history, ui.SCENE_STYLE, True, None, state
            )

        new_state = out[4]
        self.assertEqual(new_state["shots"][1]["caption"], "这个二五仔有点可爱")
        texts = [str(item.get("content") or "") for item in out[0]]
        self.assertIn("第 2 张的字幕改成「这个二五仔有点可爱」了", " / ".join(texts))
        self.assertEqual(out[0][-1]["content"][0]["path"], state["finals"][1])

        self.assertNotEqual(Path(state["finals"][1]).read_bytes(), before_second)
        self.assertEqual(Path(state["finals"][0]).read_bytes(), before_first)
        self.assertEqual(new_state["lore"], lore_before)
        self.assertEqual(new_state["finals"], finals_before)

    def test_edit_twice_stacks_from_raw(self):
        history, state = self._make_series_state()
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            first = ui._on_chat(
                "第2张字幕改成：第一次", history, ui.SCENE_STYLE, True, None, state
            )
            second = ui._on_chat(
                "第2张字幕改成：第二次", first[0], ui.SCENE_STYLE, True, None, first[4]
            )
        self.assertEqual(second[4]["shots"][1]["caption"], "第二次")
        self.assertIn("第二次", " / ".join(str(item.get("content") or "") for item in second[0]))

    def test_index_out_of_range(self):
        history, state = self._make_series_state()
        out = ui._on_chat("第9张字幕改成：x", history, ui.SCENE_STYLE, True, None, state)
        self.assertIn("这组只有 3 张", str(out[0][-1]["content"]))
        self.assertEqual(out[4], state)

    def test_no_series_context(self):
        out = ui._on_chat("第2张字幕改成：x", [], ui.SCENE_STYLE, True, None, {})
        self.assertIn("没有一组图可以改", str(out[0][-1]["content"]))

    def test_empty_caption_asks(self):
        history, state = self._make_series_state()
        out = ui._on_chat("第2张字幕改成：", history, ui.SCENE_STYLE, True, None, state)
        self.assertIn("要改成什么", str(out[0][-1]["content"]))
        self.assertEqual(out[4], state)

    def test_redraw_now_plans_single_shot(self):
        # 114 号起「重画第 N 张」不再回「还没接上」，而是排一个单张计划等确认
        history, state = self._make_series_state()
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("第2张重画", history, ui.SCENE_STYLE, True, None, state)
        self.assertIn("只重画第 2 张", str(out[0][-1]["content"]))
        self.assertEqual(out[4]["replace_shot"], 2)


if __name__ == "__main__":
    unittest.main()
