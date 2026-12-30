"""A1-1 计划器与能力地图测试：离线、只用临时目录做输入图。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent import capabilities
from agent.brief import BriefError, parse_brief, validate_brief
from agent.contracts import Brief, Plan, Step
from agent.planner import (
    PlannerError,
    color_params_from_text,
    describe_plan,
    estimate,
    plan,
)

STYLE_NAMES = ["古典油画", "水彩", "电影感", "赛博朋克", "国风工笔"]


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "portrait.png"
        self.image.write_bytes(b"\x89PNG\r\n\x1a\n")

    def make_brief(self, text: str, inputs: list[str] | None = None) -> Brief:
        brief = parse_brief(
            text,
            inputs=[str(self.image)] if inputs is None else inputs,
            style_names=STYLE_NAMES,
        )
        return validate_brief(brief)


class PlanTest(BaseCase):
    def test_style_plan_three_steps(self):
        result = plan(self.make_brief("把这张图改成水彩，别改脸，别加字"))
        self.assertEqual([step.kind for step in result.steps], ["style.transfer", "critic", "deliver"])
        self.assertEqual([step.id for step in result.steps], ["style", "critic", "deliver"])

    def test_style_step_params(self):
        result = plan(self.make_brief("把这张图改成水彩，别改脸"))
        params = result.steps[0].params
        self.assertEqual(params["style"], "水彩")
        # 99 号：不再有 mode 参数，步骤标题只说「按「水彩」渲染」
        self.assertNotIn("mode", params)
        self.assertIn("水彩", result.steps[0].title)
        self.assertNotIn("轻量", result.steps[0].title)
        self.assertNotIn("彻底", result.steps[0].title)
        self.assertEqual(params["inputs"], [str(self.image.resolve())])
        self.assertIn("no_face_change", params["hard_requirements"])
        self.assertIn("extra", params)

    def test_describe_plan(self):
        result = plan(self.make_brief("把这张图改成水彩，别改脸，别加字"))
        lines = describe_plan(result)
        self.assertEqual(len(lines), 3)
        self.assertIn("水彩", lines[0])
        self.assertIn("不改脸", lines[1])
        self.assertIn("outputs/", lines[2])

    def test_compose_plan_three_steps(self):
        brief = self.make_brief("做一张格温+卡皮巴拉的水彩合成")
        result = plan(brief)
        self.assertEqual(
            [step.kind for step in result.steps],
            ["workshop.compose", "critic", "deliver"],
        )
        self.assertEqual([step.id for step in result.steps], ["compose", "critic", "deliver"])

    def test_compose_step_params(self):
        brief = self.make_brief("做一张格温+卡皮巴拉的水彩合成")
        result = plan(brief)
        params = result.steps[0].params
        self.assertEqual(params["inputs"], [str(self.image.resolve())])
        self.assertEqual(params["style"], "水彩")
        self.assertTrue(params["prompt"])
        self.assertIn(params["prompt"], (brief.goal, (brief.extra or {}).get("compose_prompt")))
        self.assertEqual(params["size"], "2K")

    def test_compose_estimate(self):
        result = plan(self.make_brief("做一张格温+卡皮巴拉的水彩合成"))
        info = estimate(result)
        self.assertEqual(info["images"], 1)
        self.assertEqual(info["cost_cny"], 0.12)
        self.assertEqual(info["latency_s"], (20, 120))

    def test_element_plan(self):
        brief = Brief(
            goal="只改这个元素",
            scenario="element",
            style="水彩",
            inputs=[str(self.image)],
            max_images=1,
        )
        result = plan(brief)
        self.assertEqual(
            [step.kind for step in result.steps], ["style.element", "critic", "deliver"]
        )
        self.assertEqual(result.steps[0].params["style"], "水彩")

    def test_estimate_element_cost(self):
        brief = Brief(
            goal="只改这个元素",
            scenario="element",
            style="水彩",
            inputs=[str(self.image)],
            max_images=1,
        )
        info = estimate(plan(brief))
        self.assertEqual(info["images"], 1)
        self.assertEqual(info["cost_cny"], 0.12)

    def test_color_plan(self):
        result = plan(self.make_brief("帮我调一下色，亮一点"))
        self.assertEqual(
            [step.kind for step in result.steps], ["color.adjust", "critic", "deliver"]
        )
        params = result.steps[0].params
        self.assertEqual(
            set(params["params"]),
            {"temperature", "brightness", "contrast", "saturation", "sharpness", "vignette"},
        )
        self.assertEqual(params["params"]["brightness"], 20)

    def test_color_params_from_text(self):
        cases = {
            "调暖一点": ("temperature", 25),
            "偏冷": ("temperature", -25),
            "提亮": ("brightness", 20),
            "压暗": ("brightness", -20),
            "低饱和": ("saturation", -20),
            "锐化": ("sharpness", 20),
            "暗角重一些": ("vignette", 30),
        }
        for text, (key, value) in cases.items():
            self.assertEqual(color_params_from_text(text)[key], value, text)

        default = color_params_from_text("随便调一下")
        self.assertEqual((default["temperature"], default["contrast"]), (10, 5))

    def test_color_negation_skips(self):
        params = color_params_from_text("不要太亮，别加暗角")
        self.assertEqual(params["brightness"], 0)
        self.assertEqual(params["vignette"], 0)

    def test_color_positive_unchanged(self):
        params = color_params_from_text("略微提亮，暗角重一点")
        self.assertEqual(params["brightness"], 20)
        self.assertEqual(params["vignette"], 30)

    def test_color_negation_same_clause_only(self):
        self.assertEqual(color_params_from_text("不要冷，暖一点")["temperature"], 25)
        self.assertEqual(color_params_from_text("不要太暗，亮一点")["brightness"], 20)

    def test_color_negation_leading_clause(self):
        self.assertEqual(color_params_from_text("别太冷，暖一点")["temperature"], 25)
        params = color_params_from_text("不要太亮，别加暗角")
        self.assertEqual(params["brightness"], 0)
        self.assertEqual(params["vignette"], 0)

    def test_color_false_friend_tebie(self):
        self.assertEqual(color_params_from_text("不要让它变得特别暖")["temperature"], 25)
        self.assertEqual(color_params_from_text("特别亮一点")["brightness"], 20)

    def test_color_false_friend_other(self):
        self.assertEqual(color_params_from_text("区别不大，亮一点")["brightness"], 20)
        params = color_params_from_text("不要太亮，别加暗角")
        self.assertEqual(params["brightness"], 0)
        self.assertEqual(params["vignette"], 0)

    def test_meme_plan(self):
        result = plan(self.make_brief("做个梗图"))
        self.assertEqual(
            [step.kind for step in result.steps], ["meme.generate", "critic", "deliver"]
        )
        self.assertEqual(result.steps[0].params["size"], "2K")
        self.assertEqual(result.steps[0].params["inputs"], [str(self.image.resolve())])

    def test_long_goal_title_ends_with_ellipsis(self):
        # 99 号：长描述截断时带省略号，别停在半句话上
        goal = "把参考图里的柯基做成赛博朋克风格海报，玩打工人加班的日常梗"
        brief = Brief(goal=goal, scenario="meme", style="赛博朋克", inputs=[str(self.image)], max_images=1)
        title = plan(brief).steps[0].title
        self.assertEqual(title, f"梗图「{goal[:23]}…」")
        short = Brief(goal="做个梗图", scenario="meme", style="赛博朋克", inputs=[str(self.image)], max_images=1)
        self.assertEqual(plan(short).steps[0].title, "梗图「做个梗图」")
        self.assertNotIn("…", plan(short).steps[0].title)

    def test_estimate_color_zero_cost(self):
        brief = Brief(
            goal="调暖一点",
            scenario="color",
            inputs=[str(self.image)],
            max_images=1,
        )
        result = estimate(plan(brief))
        self.assertEqual(result["images"], 0)
        self.assertEqual(result["cost_cny"], 0.0)
        self.assertEqual(result["latency_s"], (1, 3))

    def test_unknown_scenario(self):
        brief = Brief(goal="随便", scenario="auto")
        with self.assertRaises(BriefError):
            plan(brief)

    def test_style_hotspot_in_params(self):
        brief = self.make_brief("把这张图改成水彩，暖色胶片")
        brief.hotspot = {"event": "GEN vs BLG", "meme_point": "萌宠对峙"}

        params = plan(brief).steps[0].params
        self.assertEqual(params["hotspot"]["event"], "GEN vs BLG")
        self.assertEqual(params["extra"], (brief.extra or {}).get("extra_text", ""))
        self.assertNotIn("GEN vs BLG", params["extra"])

    def test_compose_hotspot_in_params(self):
        brief = self.make_brief("做一张格温+卡皮巴拉的水彩合成")
        brief.hotspot = {"event": "GEN vs BLG", "meme_point": "萌宠对峙"}
        expected_prompt = (brief.extra or {}).get("compose_prompt") or brief.goal

        params = plan(brief).steps[0].params
        self.assertEqual(params["hotspot"]["event"], "GEN vs BLG")
        self.assertEqual(params["prompt"], expected_prompt)


class CapabilityTest(unittest.TestCase):
    def test_rows_ten(self):
        rows = capabilities.rows()
        self.assertEqual(len(rows), 10)
        ids = [row["id"] for row in rows]
        self.assertIn("meme.generate", ids)
        self.assertIn("image.create", ids)
        labels = {row["id"]: row["status_label"] for row in rows}
        self.assertEqual(labels["style.element"], "可用（需复核）")
        self.assertEqual(set(rows[0]), {
            "id", "name", "status", "status_label", "module", "entry",
            "inputs", "outputs", "limits", "latency_s", "unit_cost_cny",
            "failure_modes", "suitable_for",
        })

    def test_render_markdown(self):
        text = capabilities.render_markdown()
        self.assertIn("| 能力 |", text)
        self.assertIn("| --- |", text)
        for name in capabilities.NAMES.values():
            self.assertIn(name, text)

    def test_require_unknown(self):
        with self.assertRaises(capabilities.CapabilityError) as ctx:
            capabilities.require("no.such")
        self.assertIn("未注册的能力", str(ctx.exception))

    def test_require_element_ready(self):
        spec = capabilities.require("style.element")
        self.assertEqual(spec.id, "style.element")
        self.assertEqual(spec.status, "beta")


class EstimateTest(BaseCase):
    def test_estimate_one_style_step(self):
        result = plan(self.make_brief("把这张图改成水彩"))
        info = estimate(result)
        self.assertEqual(info["images"], 1)
        self.assertEqual(info["cost_cny"], 0.12)
        self.assertEqual(info["latency_s"], (20, 90))

    def test_estimate_without_style_step(self):
        info = estimate(Plan(steps=[Step(id="deliver", kind="deliver", title="保存成品")]))
        self.assertEqual(info, {"images": 0, "cost_cny": 0.0, "latency_s": (0, 0)})


class StepParamsTest(unittest.TestCase):
    def test_params_round_trip(self):
        step = Step(id="s1", kind="style", title="旧", params={"x": 1})
        again = Step.from_dict(step.to_dict())
        self.assertEqual(again.params, {"x": 1})

    def test_old_step_without_params(self):
        step = Step.from_dict({"id": "s1", "kind": "style", "title": "旧"})
        self.assertEqual(step.params, {})
        plan_obj = Plan.from_dict({"steps": [{"id": "s1", "kind": "style", "title": "旧"}]})
        self.assertEqual(plan_obj.steps[0].params, {})


if __name__ == "__main__":
    unittest.main()
