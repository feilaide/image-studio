"""106 号：自由创作（0 张参考图也能出图）。零联网，全部 mock / 临时目录。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import numpy as np

from agent import director
from agent.contracts import Brief
from agent.planner import estimate, plan
from agent.runtime import AgentRuntime
from agent.brief import parse_brief, validate_brief


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "ref.png"
        Image.new("RGB", (96, 96), (120, 160, 200)).save(self.image)

    def make_runtime(self) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
        )


class BriefCreateTest(BaseCase):
    def test_parse_brief_create(self):
        brief = parse_brief("做一张韩立名震天南的宣传图", inputs=[])
        self.assertEqual(brief.scenario, "create")
        validate_brief(brief)  # 0 张参考图不报错
        self.assertEqual(brief.inputs, [])

    def test_validate_create_allows_zero_inputs(self):
        brief = Brief(goal="画一只赛博柯基吃火锅", scenario="create", max_images=2)
        validate_brief(brief)
        self.assertEqual(brief.scenario, "create")

    def test_validate_create_rejects_too_many(self):
        from agent.brief import BriefError

        brief = Brief(
            goal="画一只赛博柯基",
            scenario="create",
            inputs=[str(self.image)] * 4,
        )
        with self.assertRaises(BriefError) as ctx:
            validate_brief(brief)
        self.assertIn("最多 3 张参考图", str(ctx.exception))

    def test_plan_and_estimate(self):
        brief = Brief(goal="画一只赛博柯基吃火锅", scenario="create", max_images=2)
        result = plan(brief)
        first = result.steps[0]
        self.assertEqual(first.kind, "image.create")
        self.assertEqual(first.params["inputs"], [])
        info = estimate(result)
        self.assertEqual(info["images"], 1)
        self.assertEqual(info["cost_cny"], 0.12)

    def test_summary_says_reference(self):
        from agent.brief import brief_summary

        brief = Brief(goal="画一只赛博柯基", scenario="create", max_images=1)
        summary = brief_summary(brief)
        self.assertIn("自由创作", summary)
        self.assertIn("0 张参考", summary)


class RuntimeCreateTest(BaseCase):
    def test_create_without_input_runs(self):
        runtime = self.make_runtime()
        summary = runtime.run(
            Brief(goal="画一只赛博柯基吃火锅", scenario="create", max_images=2)
        )

        self.assertEqual(summary["status"], "done")
        self.assertEqual([step["id"] for step in summary["steps"]], ["create", "critic", "deliver"])
        self.assertEqual(summary["images_used"], 1)
        self.assertTrue(Path(summary["final"]).is_file())

    def test_create_with_one_input_passes_refs(self):
        runtime = self.make_runtime()
        captured: dict = {}
        # 噪点图：critic 的本地体检会把纯色图判成空白
        noise = np.random.default_rng(7).integers(0, 256, (256, 256, 3), dtype=np.uint8)
        fake = Image.fromarray(noise, "RGB")

        def fake_generate(ctx, prompt, refs=None, size="2K", *, task="style.transfer", model=None):
            captured["refs"] = refs
            captured["task"] = task
            captured["prompt"] = prompt
            return fake

        with patch("agent.runtime.gateway.generate", side_effect=fake_generate):
            summary = runtime.run(
                Brief(
                    goal="照这张图再创作一张宣传图",
                    scenario="create",
                    inputs=[str(self.image)],
                    max_images=1,
                )
            )

        self.assertEqual(summary["status"], "done")
        self.assertEqual(len(captured["refs"]), 1)
        self.assertEqual(captured["task"], "image.create")
        self.assertIn("宣传图", captured["prompt"])


class MemeZeroInputTest(BaseCase):
    def test_validate_meme_zero_inputs(self):
        brief = Brief(goal="做个梗图：老板画的饼", scenario="meme", max_images=1)
        validate_brief(brief)
        self.assertEqual(brief.inputs, [])

    def test_meme_runs_without_input(self):
        runtime = self.make_runtime()
        summary = runtime.run(Brief(goal="做个梗图：老板画的饼", scenario="meme", max_images=1))
        self.assertEqual(summary["status"], "done")
        self.assertTrue(Path(summary["final"]).is_file())


class DirectorCreateTest(BaseCase):
    def test_rules_create_without_image(self):
        intent = director.intent_from_rules("帮我画一张异人之下诸葛青的竖图", has_input=False)
        self.assertEqual(intent.action, "create")
        self.assertEqual(intent.scenario, "create")
        self.assertEqual(intent.missing, ())
        self.assertEqual(intent.aspect, "3:4")

    def test_rules_style_with_image_unchanged(self):
        intent = director.intent_from_rules("把这张图改成水彩", has_input=True)
        self.assertEqual(intent.scenario, "style")

    def test_json_create(self):
        intent = director.intent_from_json(
            {"action": "create", "scenario": "create", "goal": "画一张海报"},
            "画一张海报",
            has_input=False,
        )
        self.assertEqual(intent.scenario, "create")
        self.assertEqual(intent.missing, ())

    def test_brief_from_intent_without_image(self):
        from agent.ui import _brief_from_intent

        intent = director.Intent(
            action="create", scenario="create", goal="画一张诸葛青梗图"
        )
        brief = _brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.inputs, [])
        self.assertEqual(brief.scenario, "create")

        # None 也不能变成 ["None"]
        self.assertEqual(_brief_from_intent(intent, None, mock=True).inputs, [])


class ChatCreateTest(BaseCase):
    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def test_on_chat_create_without_image_plans(self):
        from agent import ui

        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("帮我画一张韩立宣传图", [], "风格化", True, None)

        history = out[0]
        text = "\n".join(str(item.get("content") or "") for item in history)
        self.assertIn("我打算这么干", text)
        self.assertNotIn("先给我一张图", text)
        self.assertTrue(out[4].get("session"))


if __name__ == "__main__":
    unittest.main()
