"""108 号：组图（shots）契约与整组交付。零联网，全部 mock / 临时目录。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent.brief import BriefError, brief_summary, validate_brief
from agent.contracts import Brief
from agent.planner import PlannerError, estimate, plan
from agent.runtime import AgentRuntime


def noise_image(size: int = 256, seed: int = 3) -> Image.Image:
    rng = np.random.default_rng(seed)
    data = rng.integers(0, 256, (size, size, 3), dtype=np.uint8)
    return Image.fromarray(data, "RGB")


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "portrait.png"
        noise_image(seed=9).save(self.image)

    def shots(self, count: int = 3, caption_on: int = 0) -> list[dict]:
        items = []
        for index in range(1, count + 1):
            shot = {"title": f"分镜{index}", "visual": f"第 {index} 张的画面：主体在台阶上抬头"}
            if index == caption_on:
                shot["caption"] = f"第 {index} 张字幕"
            items.append(shot)
        return items

    def make_brief(self, **kwargs) -> Brief:
        data = {
            "goal": "做一组国风工笔画分镜",
            "scenario": "style",
            "style": "水彩",
            "inputs": [str(self.image)],
            "max_images": 3,
            "budget_cny": 1.0,
            "max_seconds": 300,
        }
        data.update(kwargs)
        return Brief(**data)

    def make_runtime(self) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
        )


class ValidateShotsTest(BaseCase):
    def test_three_shots_ok(self):
        brief = self.make_brief(shots=self.shots(3))
        validate_brief(brief)
        self.assertEqual(len(brief.shots), 3)
        self.assertIn("组图 3 张", brief_summary(brief))

    def test_missing_visual_names_index(self):
        shots = self.shots(3)
        shots[1]["visual"] = "   "
        with self.assertRaises(BriefError) as ctx:
            validate_brief(self.make_brief(shots=shots))
        self.assertIn("第 2 张", str(ctx.exception))

    def test_too_many_shots(self):
        with self.assertRaises(BriefError) as ctx:
            validate_brief(self.make_brief(shots=self.shots(5), max_images=4))
        self.assertIn("2–4 张", str(ctx.exception))

    def test_exceeds_max_images(self):
        with self.assertRaises(BriefError) as ctx:
            validate_brief(self.make_brief(shots=self.shots(3), max_images=2))
        self.assertIn("超过本次张数上限", str(ctx.exception))


class PlanShotsTest(BaseCase):
    def test_series_plan_and_estimate(self):
        brief = self.make_brief(shots=self.shots(3))
        result = plan(brief)
        self.assertEqual([step.kind for step in result.steps], ["series.render", "deliver"])
        self.assertEqual(len(result.steps[0].params["shots"]), 3)

        info = estimate(result)
        self.assertEqual(info["images"], 3)
        self.assertEqual(info["cost_cny"], 0.36)

    def test_color_scene_rejected(self):
        with self.assertRaises(PlannerError) as ctx:
            plan(self.make_brief(scenario="color", style="", shots=self.shots(2)))
        self.assertIn("组图暂只支持", str(ctx.exception))

    def test_no_shots_keeps_old_plan(self):
        kinds = [step.kind for step in plan(self.make_brief()).steps]
        self.assertEqual(kinds, ["style.transfer", "critic", "deliver"])


class RuntimeSeriesTest(BaseCase):
    def test_style_series_with_caption(self):
        runtime = self.make_runtime()
        summary = runtime.run(
            self.make_brief(shots=self.shots(3, caption_on=2), max_images=3)
        )

        self.assertEqual(summary["status"], "done")
        self.assertEqual([step["status"] for step in summary["steps"]], ["done", "done"])
        self.assertEqual(summary["images_used"], 3)

        finals = [Path(p) for p in summary["finals"]]
        self.assertEqual(len(finals), 3)
        self.assertEqual(len(summary["shots"]), 3)
        for index, path in enumerate(finals, start=1):
            self.assertTrue(path.is_file(), path)
            self.assertEqual(path.parent.name, "_mock")
            self.assertIn(runtime.run_id, path.name)
            self.assertIn(f"_{index:02d}", path.name)

        # 第 2 张叠了字幕（底部黑条），第 1 张没有
        with Image.open(finals[0]) as first:
            img = first.convert("RGB")
            width, height = img.size
            self.assertGreater(sum(img.getpixel((width // 2, height - 3))), 120)
        with Image.open(finals[1]) as second:
            img = second.convert("RGB")
            width, height = img.size
            self.assertLess(sum(img.getpixel((width // 2, height - 3))), 120)

    def test_create_series_without_input(self):
        runtime = self.make_runtime()
        summary = runtime.run(
            Brief(
                goal="画一组赛博柯基分镜",
                scenario="create",
                shots=self.shots(2),
                max_images=2,
                budget_cny=1.0,
                max_seconds=300,
            )
        )
        self.assertEqual(summary["status"], "done")
        self.assertEqual(len(summary["finals"]), 2)

    def test_meme_series_without_input(self):
        runtime = self.make_runtime()
        summary = runtime.run(
            Brief(
                goal="做一组老板画饼梗图",
                scenario="meme",
                shots=self.shots(2),
                max_images=2,
                budget_cny=1.0,
                max_seconds=300,
            )
        )
        self.assertEqual(summary["status"], "done")
        self.assertEqual(len(summary["finals"]), 2)

    def test_one_shot_failure_does_not_stop(self):
        runtime = self.make_runtime()
        ok = noise_image(seed=11)
        with patch(
            "agent.runtime.gateway.generate",
            side_effect=[ok, RuntimeError("boom"), ok],
        ):
            summary = runtime.run(self.make_brief(shots=self.shots(3), max_images=3))

        self.assertEqual(summary["status"], "done")
        self.assertEqual(len(summary["finals"]), 2)
        self.assertEqual(summary["shots"][1]["image"], "")
        self.assertIn("boom", summary["shots"][1].get("error", ""))

    def test_all_shots_fail(self):
        runtime = self.make_runtime()
        with patch("agent.runtime.gateway.generate", side_effect=RuntimeError("boom")):
            summary = runtime.run(self.make_brief(shots=self.shots(2), max_images=2))

        self.assertEqual(summary["status"], "failed")
        self.assertEqual(summary["finals"], [])


class FormatSummaryTest(BaseCase):
    def test_multi_final_text(self):
        from agent import ui

        summary = {
            "status": "done",
            "final": str(self.tmp / "agent_r_水彩_01.jpg"),
            "finals": [
                str(self.tmp / "agent_r_水彩_01.jpg"),
                str(self.tmp / "agent_r_水彩_02.jpg"),
                str(self.tmp / "agent_r_水彩_03.jpg"),
            ],
            "attempts": [],
            "verdict": {},
            "mock": True,
        }
        text = ui.format_summary(summary)
        self.assertIn("3 张", text)

    def test_series_summary_says_pass_count_not_attempt(self):
        """110 号验收修复：组图的 attempts 是分镜序号，摘要要写「x/y 张过审」而不是「第 3 次通过」。"""
        from agent import ui

        summary = {
            "status": "done",
            "final": str(self.tmp / "agent_r_水彩_01.jpg"),
            "finals": [
                str(self.tmp / "agent_r_水彩_01.jpg"),
                str(self.tmp / "agent_r_水彩_02.jpg"),
                str(self.tmp / "agent_r_水彩_03.jpg"),
            ],
            "shots": [{"shot": i, "image": str(self.tmp / f"s{i}.jpg")} for i in (1, 2, 3)],
            "attempts": [
                {"attempt": i, "shot": i, "image": str(self.tmp / f"s{i}.jpg"), "passed": True, "score": None}
                for i in (1, 2, 3)
            ],
            "verdict": {"method": "series"},
            "mock": True,
        }
        text = ui.format_summary(summary)
        self.assertIn("3/3 张过审", text)
        self.assertNotIn("次通过", text)


if __name__ == "__main__":
    unittest.main()
