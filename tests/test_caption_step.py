"""107 号：后期叠字幕（caption 步骤）。零联网，全部 mock / 临时目录。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from agent import critic
from agent.brief import brief_summary, validate_brief
from agent.contracts import Brief
from agent.critic import CriticVerdict
from agent.planner import estimate, plan
from agent.runtime import AgentRuntime


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "portrait.png"
        rng = np.random.default_rng(5)
        noise = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
        Image.fromarray(noise, "RGB").save(self.image)

    def make_brief(self, **kwargs) -> Brief:
        data = {
            "goal": "把这张图改成水彩，别改脸",
            "scenario": "style",
            "style": "水彩",
            "inputs": [str(self.image)],
            "max_images": 1,
            "budget_cny": 0.5,
            "max_seconds": 120,
        }
        data.update(kwargs)
        return Brief(**data)

    def make_runtime(self, reviewer=None) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True,
            reviewer=reviewer,
        )


class PlanCaptionTest(BaseCase):
    def test_caption_inserts_step(self):
        brief = self.make_brief(caption="平A先手，你怕不怕")
        kinds = [step.kind for step in plan(brief).steps]
        self.assertEqual(kinds, ["style.transfer", "caption.draw", "critic", "deliver"])

        info = estimate(plan(brief))
        self.assertEqual(info["images"], 1)
        self.assertEqual(info["cost_cny"], 0.12)

    def test_no_caption_keeps_three_steps(self):
        kinds = [step.kind for step in plan(self.make_brief()).steps]
        self.assertEqual(kinds, ["style.transfer", "critic", "deliver"])

    def test_no_text_hard_requirement_disables_caption(self):
        brief = self.make_brief(caption="平A先手", hard_requirements=["no_text"])
        validate_brief(brief)
        self.assertEqual(brief.caption, "")
        self.assertEqual(len(plan(brief).steps), 3)

    def test_color_scene_never_captions(self):
        brief = self.make_brief(scenario="color", style="", caption="亮一点")
        kinds = [step.kind for step in plan(brief).steps]
        self.assertNotIn("caption.draw", kinds)


class ValidateCaptionTest(BaseCase):
    def test_blank_caption_cleared(self):
        brief = self.make_brief(caption="   ")
        validate_brief(brief)
        self.assertEqual(brief.caption, "")

    def test_unknown_style_falls_back(self):
        brief = self.make_brief(caption="字幕", caption_style="xxx")
        validate_brief(brief)
        self.assertEqual(brief.caption_style, "subtitle")

    def test_caption_truncated(self):
        brief = self.make_brief(caption="字" * 200)
        validate_brief(brief)
        self.assertEqual(len(brief.caption), 120)

    def test_summary_shows_caption(self):
        brief = self.make_brief(caption="平A先手，你怕不怕")
        self.assertIn("字幕：", brief_summary(brief))
        self.assertNotIn("字幕：", brief_summary(self.make_brief()))


class RuntimeCaptionTest(BaseCase):
    def test_run_with_caption(self):
        runtime = self.make_runtime()
        summary = runtime.run(self.make_brief(caption="测试字幕ABC"))

        self.assertEqual(summary["status"], "done")
        self.assertEqual(
            [step["status"] for step in summary["steps"]], ["done"] * 4
        )
        final = Path(summary["final"])
        self.assertTrue(final.is_file())

        with Image.open(final) as im:
            img = im.convert("RGB")
            width, height = img.size
            # mock 原图底部是亮渐变，叠字幕条后底部中间接近黑色
            self.assertLess(sum(img.getpixel((width // 2, height - 3))), 120)

    def test_critic_sees_captioned_image(self):
        seen: dict = {}

        def reviewer(image_path, brief):
            seen["path"] = str(image_path)
            return CriticVerdict(passed=True, score=4.5, method="vlm")

        runtime = self.make_runtime(reviewer=reviewer)
        summary = runtime.run(self.make_brief(caption="平A先手"))

        self.assertEqual(summary["status"], "done")
        self.assertIn("captioned", Path(seen["path"]).name)

    def test_review_prompt_mentions_caption(self):
        brief = self.make_brief(caption="平A先手")
        _, user_prompt, _ = critic.build_review_messages(brief, self.image)
        self.assertIn("后期字幕", user_prompt)
        self.assertIn("平A先手", user_prompt)


if __name__ == "__main__":
    unittest.main()
