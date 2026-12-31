"""114 号：重画第 N 张（单张计划 → 确认 → 覆盖回组图那一张）。零联网，全部 mock。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent import ui
from agent.runtime import AgentRuntime


class RedrawBase(unittest.TestCase):
    TEXT = "帮我做一组3张16:9的凡人修仙传边界大战宣传图"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.out_dir = self.tmp / "outputs"

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.out_dir,
            mock=kwargs.get("mock", True),
        )

    def series_state(self) -> tuple[list, dict]:
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(self.TEXT, [], ui.SCENE_STYLE, True, None, None)
            history, _, _, state = ui._on_go(out[0], out[4])
        return history, state

    def ask(self, text: str, history: list, state: dict):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            return ui._on_chat(text, history, ui.SCENE_STYLE, True, None, state)

    def go(self, history: list, state: dict):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            return ui._on_go(history, state)

    @staticmethod
    def images_in(history: list) -> list:
        return [
            item
            for item in history
            if isinstance(item.get("content"), list)
            and any(part.get("type") == "image" for part in item["content"])
        ]


class PlanRedrawTest(RedrawBase):
    def test_plan_reply(self):
        history, state = self.series_state()
        finals_before = list(state["finals"])

        out = self.ask("重画第 2 张", history, state)
        text = str(out[0][-1]["content"])

        self.assertIn("只重画第 2 张", text)
        self.assertIn("我打算这么干", text)
        self.assertEqual(out[4]["replace_shot"], 2)
        self.assertTrue(out[4]["session"])
        self.assertEqual(out[4]["finals"], finals_before)
        self.assertIs(out[2]["visible"], True)
        self.assertEqual(out[2]["value"], "▶ 就按这个做")

    def test_brief_built_for_single_shot(self):
        history, state = self.series_state()
        out = self.ask("重画第 2 张，银月换成偷瞄的表情", history, state)
        brief = ui.runtime_for_session(out[4]["session"]).brief

        self.assertIn("只重画第 2 张", brief.goal)
        self.assertIn("银月换成偷瞄的表情", brief.goal)
        self.assertEqual(brief.shots, [])
        self.assertEqual(brief.max_images, 1)
        self.assertEqual(brief.caption, state["shots"][1]["caption"])
        self.assertEqual(brief.caption_style, "subtitle")
        self.assertIn("lore", brief.extra)
        self.assertNotIn("concept", brief.extra)

    def test_planning_touches_no_image(self):
        history, state = self.series_state()
        before = [Path(p).read_bytes() for p in state["finals"]]
        self.ask("重画第 2 张", history, state)
        self.assertEqual([Path(p).read_bytes() for p in state["finals"]], before)

    def test_out_of_range(self):
        history, state = self.series_state()
        out = self.ask("第9张重画", history, state)
        self.assertIn("这组只有 3 张", str(out[0][-1]["content"]))
        self.assertEqual(out[4], state)

    def test_empty_tweak_still_plans(self):
        history, state = self.series_state()
        out = self.ask("第2张重画", history, state)
        brief = ui.runtime_for_session(out[4]["session"]).brief
        visual = str(state["shots"][1]["visual"])
        self.assertIn("只重画第 2 张：", brief.goal)
        self.assertIn(visual, brief.goal)


class ConfirmRedrawTest(RedrawBase):
    def test_confirm_replaces_only_target(self):
        history, state = self.series_state()
        before = [Path(p).read_bytes() for p in state["finals"]]
        plan = self.ask("重画第 2 张，银月换成偷瞄的表情", history, state)
        out = self.go(plan[0], plan[4])
        new_state = out[3]

        self.assertNotEqual(Path(state["finals"][1]).read_bytes(), before[1])
        self.assertEqual(Path(state["finals"][0]).read_bytes(), before[0])
        self.assertEqual(Path(state["finals"][2]).read_bytes(), before[2])

        row = new_state["shots"][1]
        self.assertEqual(row["image"], state["finals"][1])
        self.assertTrue(Path(row["raw"]).is_file())
        self.assertNotEqual(row["raw"], state["finals"][1])
        self.assertEqual(len(new_state["finals"]), 3)
        self.assertEqual(new_state["replace_shot"], 0)
        self.assertEqual(new_state["replaced"], 2)

        images = self.images_in(out[0])
        self.assertEqual(len(images[-1]["content"]), 1)
        self.assertEqual(images[-1]["content"][0]["path"], state["finals"][1])
        text = " / ".join(str(item.get("content") or "") for item in out[0])
        self.assertIn("第 2 张重画好了", text)
        self.assertIn("第 2 张字幕改成", str(out[0][-1]["content"]))
        self.assertEqual(len(list(self.out_dir.glob("**/*.jpg"))), 3)

    def test_edit_caption_after_redraw(self):
        history, state = self.series_state()
        plan = self.ask("重画第 2 张", history, state)
        after_go = self.go(plan[0], plan[4])
        state = after_go[3]
        before = Path(state["finals"][1]).read_bytes()

        out = self.ask("第2张字幕改成：换了个新字幕", after_go[0], state)
        self.assertEqual(out[4]["shots"][1]["caption"], "换了个新字幕")
        self.assertNotEqual(Path(state["finals"][1]).read_bytes(), before)

    def test_redraw_third_after_second(self):
        history, state = self.series_state()
        plan = self.ask("重画第 2 张", history, state)
        state = self.go(plan[0], plan[4])[3]
        before = [Path(p).read_bytes() for p in state["finals"]]

        plan3 = self.ask("重画第 3 张", history, state)
        self.assertEqual(plan3[4]["replace_shot"], 3)
        out = self.go(plan3[0], plan3[4])
        new_state = out[3]

        self.assertEqual(new_state["replaced"], 3)
        self.assertNotEqual(Path(state["finals"][2]).read_bytes(), before[2])
        self.assertEqual(Path(state["finals"][0]).read_bytes(), before[0])
        self.assertEqual(Path(state["finals"][1]).read_bytes(), before[1])


class MemoryTest(RedrawBase):
    def test_redraw_adds_no_memory(self):
        history, state = self.series_state()
        plan = self.ask("重画第 2 张", history, state)
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_go_with_memory(plan[0], plan[4], [])
        self.assertEqual(out[4], [])

    def test_normal_series_still_adds_memory(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(self.TEXT, [], ui.SCENE_STYLE, True, None, None)
            result = ui._on_go_with_memory(out[0], out[4], [])
        self.assertEqual(len(result[4]), 1)


if __name__ == "__main__":
    unittest.main()
