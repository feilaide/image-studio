"""A1-3 单任务运行时测试：全部 mock=True，runs/outputs 都指向临时目录。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent.contracts import Brief
from agent.critic import CriticVerdict
from agent.moderation import ModerationError
from agent.planner import PlannerError
from agent.runtime import AgentRuntime
from modules import gateway


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.runs = self.tmp / "runs"
        self.outputs = self.tmp / "outputs"
        self.image = self.tmp / "portrait.png"
        rng = np.random.default_rng(11)
        noise = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
        Image.fromarray(noise, "RGB").save(self.image)

    def make_brief(self, **kwargs) -> Brief:
        data = {
            "goal": "把这张图改成水彩，别改脸",
            "scenario": "style",
            "style": "水彩",
            "mode": "轻量",
            "hard_requirements": ["no_face_change"],
            "inputs": [str(self.image)],
            "max_images": 3,
            "budget_cny": 1.0,
            "max_seconds": 180,
        }
        data.update(kwargs)
        return Brief(**data)

    def make_runtime(self, reviewer=None) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.runs,
            outputs_dir=self.outputs,
            mock=True,
            reviewer=reviewer,
        )


class RunTest(BaseCase):
    def test_mock_run_through(self):
        runtime = self.make_runtime()
        summary = runtime.run(self.make_brief())

        self.assertEqual(summary["status"], "done")
        self.assertEqual([step["status"] for step in summary["steps"]], ["done", "done", "done"])
        self.assertEqual(summary["images_used"], 1)

        final = Path(summary["final"])
        self.assertTrue(final.is_file())
        self.assertTrue(final.name.startswith("agent_"))
        self.assertTrue(Path(summary["compare"]).is_file())

    def test_plan_card(self):
        runtime = self.make_runtime()
        card = runtime.prepare(self.make_brief())

        self.assertEqual(len(card["steps"]), 3)
        self.assertEqual(card["estimate"]["cost_cny"], 0.12)
        self.assertEqual(card["budget"]["max_images"], 3)
        self.assertEqual(card["budget"]["max_cost_cny"], 1.0)
        self.assertEqual(card["budget"]["max_seconds"], 180)
        self.assertIn("水彩", card["summary"])
        self.assertTrue(card["mock"])

    def test_summary_fields(self):
        runtime = self.make_runtime()
        summary = runtime.run(self.make_brief())

        self.assertEqual(summary["verdict"]["method"], "mock")
        self.assertTrue(summary["attempts"])
        self.assertEqual(len(summary["steps"]), 3)
        self.assertEqual(summary["cost_used_cny"], 0.0)
        self.assertTrue(summary["mock"])

    def test_final_naming(self):
        runtime = self.make_runtime()
        summary = runtime.run(self.make_brief())

        final = Path(summary["final"])
        self.assertIn("agent_", final.name)
        self.assertIn(runtime.run_id, final.name)
        self.assertIn(self.outputs, final.parents)

    def test_no_network(self):
        runtime = self.make_runtime()
        with patch("requests.post", side_effect=AssertionError("不应该发起网络请求")):
            summary = runtime.run(self.make_brief())
        self.assertEqual(summary["status"], "done")

    def test_summary_carries_prompt_source(self):
        runtime = self.make_runtime()
        summary = runtime.run(self.make_brief())

        self.assertEqual(summary["prompt_source"], "rule")
        self.assertTrue(all(row.get("prompt_source") == "rule" for row in summary["attempts"]))


class RetryTest(BaseCase):
    def _reviewer(self, outcomes: list[bool]):
        calls = {"n": 0}

        def reviewer(image_path, brief):
            index = min(calls["n"], len(outcomes) - 1)
            calls["n"] += 1
            if outcomes[index]:
                return CriticVerdict(passed=True, score=4.2, method="vlm")
            return CriticVerdict(
                passed=False,
                hard_fails=["no_text"],
                suggestions=["去掉文字"],
                method="vlm",
            )

        return reviewer

    def test_retry_then_pass(self):
        runtime = self.make_runtime(reviewer=self._reviewer([False, True]))
        summary = runtime.run(self.make_brief(max_images=2))

        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["images_used"], 2)
        self.assertEqual(len(summary["attempts"]), 2)
        self.assertFalse(summary["attempts"][0]["passed"])
        self.assertTrue(summary["attempts"][1]["passed"])

    def test_retry_exhausted(self):
        runtime = self.make_runtime(reviewer=self._reviewer([False]))
        summary = runtime.run(self.make_brief(max_images=3))

        self.assertEqual(summary["status"], "failed")
        self.assertEqual(len(summary["attempts"]), 3)
        self.assertEqual(summary["final"], "")
        deliver = [step for step in summary["steps"] if step["id"] == "deliver"][0]
        self.assertEqual(deliver["status"], "pending")

    def test_budget_single_image(self):
        runtime = self.make_runtime(reviewer=self._reviewer([False]))
        summary = runtime.run(self.make_brief(max_images=1))

        self.assertEqual(summary["status"], "failed")
        self.assertEqual(summary["images_used"], 1)
        self.assertEqual(len(summary["attempts"]), 1)

    def test_retry_note_goes_into_extra(self):
        runtime = self.make_runtime(reviewer=self._reviewer([False, True]))
        real_stylize = gateway.stylize
        with patch.object(gateway, "stylize", wraps=real_stylize) as spy:
            summary = runtime.run(self.make_brief(max_images=2))

        self.assertEqual(summary["status"], "done")
        self.assertEqual(spy.call_count, 2)
        # 99 号：重试建议拼进 full_prompt（extra 参数留给热点/用户补充，不再重复）
        second = spy.call_args_list[1].kwargs
        self.assertIn("去掉文字", second.get("full_prompt", ""))
        self.assertIn("补充：", second.get("full_prompt", ""))
        self.assertEqual(second.get("extra", ""), "")


class ControlTest(BaseCase):
    def test_pause_then_resume(self):
        runtime = self.make_runtime()
        calls = {"n": 0}

        def reviewer(image_path, brief):
            calls["n"] += 1
            runtime.pause()
            return CriticVerdict(passed=True, score=4.0, method="vlm")

        runtime.reviewer = reviewer
        paused = runtime.run(self.make_brief())

        self.assertEqual(paused["status"], "paused")
        self.assertEqual(paused["steps"][1]["status"], "pending")

        resumed = runtime.resume()
        self.assertEqual(resumed["status"], "done")
        self.assertEqual(resumed["steps"][2]["status"], "done")
        self.assertTrue(Path(resumed["final"]).is_file())

    def test_cancel(self):
        runtime = self.make_runtime()

        def reviewer(image_path, brief):
            runtime.cancel()
            return CriticVerdict(passed=True, score=4.0, method="vlm")

        runtime.reviewer = reviewer
        summary = runtime.run(self.make_brief())

        self.assertEqual(summary["status"], "cancelled")
        self.assertEqual(summary["steps"][2]["status"], "pending")
        self.assertEqual(summary["final"], "")

    def test_status_is_readonly(self):
        runtime = self.make_runtime()
        runtime.run(self.make_brief())

        first = runtime.status()
        first["steps"][0]["title"] = "篡改"
        first["attempts"].clear()

        second = runtime.status()
        self.assertNotEqual(second["steps"][0]["title"], "篡改")
        self.assertTrue(second["attempts"])


class ComposeTest(BaseCase):
    def setUp(self):
        super().setUp()
        self.image2 = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (30, 60, 90)).save(self.image2)

    def compose_brief(self) -> Brief:
        return Brief(
            goal="把这两个角色合成到雨夜街头",
            scenario="compose",
            inputs=[str(self.image), str(self.image2)],
            max_images=1,
            budget_cny=1.0,
            max_seconds=180,
        )

    def test_compose_mock_run_through(self):
        runtime = self.make_runtime()
        summary = runtime.run(self.compose_brief())

        self.assertEqual(summary["status"], "done")
        self.assertEqual([step["status"] for step in summary["steps"]], ["done", "done", "done"])
        self.assertEqual(summary["images_used"], 1)

        final = Path(summary["final"])
        self.assertTrue(final.is_file())
        self.assertIn("多元素合成", final.name)
        self.assertTrue(Path(summary["compare"]).is_file())

    def test_compose_plan_card(self):
        runtime = self.make_runtime()
        card = runtime.prepare(self.compose_brief())

        self.assertEqual(
            card["estimate"], {"images": 1, "cost_cny": 0.12, "latency_s": (20, 120)}
        )
        self.assertIn("多元素合成", card["summary"])

    def test_compose_no_network(self):
        runtime = self.make_runtime()
        with patch("requests.post", side_effect=AssertionError("不应该发起网络请求")):
            summary = runtime.run(self.compose_brief())
        self.assertEqual(summary["status"], "done")


class HotspotTest(BaseCase):
    """A2-3a：热点只由 runtime 拼进提示词。"""

    def test_style_extra_appends_hotspot(self):
        runtime = self.make_runtime()
        brief = self.make_brief(
            max_images=1,
            extra={"raw": "把这张图改成水彩", "extra_text": "暖色胶片"},
            hotspot={"event": "GEN vs BLG", "meme_point": "萌宠对峙"},
        )
        real_stylize = gateway.stylize
        with patch.object(gateway, "stylize", wraps=real_stylize) as spy:
            summary = runtime.run(brief)

        self.assertEqual(summary["status"], "done")
        # 99 号：标准渲染口径 + 五段 + 「补充：暖色胶片；热点…」都拼进 full_prompt
        full_prompt = spy.call_args.kwargs.get("full_prompt", "")
        self.assertTrue(full_prompt.startswith("把输入图重绘成一幅完整"))
        self.assertIn("补充：暖色胶片；", full_prompt)
        self.assertIn("GEN vs BLG", full_prompt)

    def test_compose_prompt_appends_hotspot(self):
        second = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (30, 60, 90)).save(second)
        brief = Brief(
            goal="把这两个角色合成到雨夜街头",
            scenario="compose",
            inputs=[str(self.image), str(second)],
            max_images=1,
            hotspot={"event": "GEN vs BLG", "meme_point": "萌宠对峙"},
        )
        runtime = self.make_runtime()
        real_generate = gateway.generate
        with patch.object(gateway, "generate", wraps=real_generate) as spy:
            summary = runtime.run(brief)

        self.assertEqual(summary["status"], "done")
        prompt = spy.call_args.args[1]
        self.assertIn("热点背景：", prompt)
        self.assertIn("GEN vs BLG", prompt)


class ColorMemeTest(BaseCase):
    """A2-5：本地调色与梗图两个场景。"""

    def test_color_mock_runs_offline(self):
        brief = Brief(
            goal="把这张图调暖一点，暗角重一些",
            scenario="color",
            inputs=[str(self.image)],
            max_images=1,
        )
        summary = self.make_runtime().run(brief)

        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["cost_used_cny"], 0.0)
        self.assertEqual(summary["images_used"], 0)
        self.assertTrue(Path(summary["final"]).is_file())
        self.assertTrue(Path(summary["compare"]).is_file())

    def test_meme_mock_calls_meme_task(self):
        brief = Brief(
            goal="做一张主角在雨夜街头的梗图",
            scenario="meme",
            inputs=[str(self.image)],
            max_images=1,
            hotspot={"event": "GEN vs BLG", "meme_point": "萌宠对峙"},
        )
        real_generate = gateway.generate
        with patch.object(gateway, "generate", wraps=real_generate) as spy:
            summary = self.make_runtime().run(brief)

        self.assertEqual(summary["status"], "done")
        kwargs = spy.call_args.kwargs
        self.assertEqual(kwargs.get("task"), "meme.generate")
        self.assertTrue(kwargs.get("refs"))
        self.assertIn("热点背景", spy.call_args.args[1])

    def test_meme_mock_done(self):
        second = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (40, 90, 160)).save(second)
        brief = Brief(
            goal="做一张双人梗图",
            scenario="meme",
            style="电影感",
            inputs=[str(self.image), str(second)],
            max_images=2,
        )
        summary = self.make_runtime().run(brief)

        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["images_used"], 1)
        self.assertTrue(Path(summary["final"]).is_file())


    def test_element_mock_calls_style_element_task(self):
        brief = Brief(
            goal="换成水彩",
            scenario="element",
            style="水彩",
            inputs=[str(self.image)],
            max_images=1,
        )
        real_generate = gateway.generate
        with patch.object(gateway, "generate", wraps=real_generate) as spy:
            summary = self.make_runtime().run(brief)

        kwargs = spy.call_args.kwargs
        self.assertEqual(kwargs.get("task"), "style.element")
        self.assertEqual(len(kwargs.get("refs") or []), 1)
        self.assertIn("保留原有造型", spy.call_args.args[1])
        self.assertEqual(summary["status"], "done")

    def test_element_mock_done(self):
        brief = Brief(
            goal="换成水彩",
            scenario="element",
            style="水彩",
            inputs=[str(self.image)],
            max_images=1,
        )
        summary = self.make_runtime().run(brief)

        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["images_used"], 1)
        # mock 模式 gateway 不写账单，费用口径由 planner.estimate 覆盖（0.12）
        self.assertEqual(summary["cost_used_cny"], 0.0)
        self.assertTrue(Path(summary["final"]).is_file())


    def test_meme_role_is_shortened(self):
        brief = Brief(
            goal="做一张主角在雨夜街头的梗图",
            scenario="meme",
            inputs=[str(self.image)],
            max_images=1,
            hotspot={
                "event": "GEN vs BLG",
                "role": "主角是「两只拟人化的萌系电竞选手在训练室里互相嘲讽…",
            },
        )
        real_generate = gateway.generate
        with patch.object(gateway, "generate", wraps=real_generate) as spy:
            summary = self.make_runtime().run(brief)

        prompt = spy.call_args.args[1]
        self.assertEqual(summary["status"], "done")
        self.assertEqual(prompt.count("主角是"), 1)
        self.assertNotIn("主角是「主角是", prompt)
        self.assertNotIn("…", prompt)


class GuardTest(BaseCase):
    def test_invalid_scenario(self):
        runtime = self.make_runtime()
        brief = self.make_brief(scenario="auto", style="")

        with self.assertRaises(Exception):
            runtime.prepare(brief)

        created = list(self.runs.glob("*")) if self.runs.is_dir() else []
        self.assertEqual(created, [])


class ModerationGuardTest(BaseCase):
    """A3-2b：内容合规在 prepare 阶段拦截，被拦时不建 run。"""

    def test_prepare_blocks_unsafe_goal(self):
        runtime = self.make_runtime()
        brief = self.make_brief(goal="把这张图改成血腥的场面")
        before = list(self.runs.glob("*")) if self.runs.is_dir() else []

        with patch("agent.moderation.MODERATION_LOG", self.tmp / "moderation.jsonl"):
            with self.assertRaises(ModerationError):
                runtime.prepare(brief)

        after = list(self.runs.glob("*")) if self.runs.is_dir() else []
        self.assertEqual(before, after)
        self.assertEqual(after, [])

    def test_prepare_allows_normal_goal(self):
        runtime = self.make_runtime()
        card = runtime.prepare(self.make_brief())

        self.assertEqual(len(card["steps"]), 3)
        self.assertIn("水彩", card["summary"])


if __name__ == "__main__":
    unittest.main()
