"""A1-4a Agent 面板测试：全部离线，不启动 Gradio 服务，不调真实 API。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gradio as gr
import numpy as np
from PIL import Image

from agent import director, ui
from agent.brief import BriefError
from agent.runtime import AgentRuntime
from agent.ui import (
    AgentUIError,
    build_agent_tab,
    build_brief_from_form,
    explain_failure,
    format_meta,
    format_plan,
    format_summary,
    gallery_paths,
    remember_runtime,
    runtime_for_session,
    style_warning,
)


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "portrait.png"
        rng = np.random.default_rng(3)
        Image.fromarray(rng.integers(0, 256, (256, 256, 3), dtype=np.uint8), "RGB").save(self.image)

    def form(self, **kwargs):
        data = {
            "goal": "",
            "style": "水彩",
            "hard_labels": ["不改脸", "不加字"],
            "extra": "",
            "max_images": 2,
            "input_path": str(self.image),
            "style_names": ["水彩", "国风工笔", "赛博朋克"],
        }
        data.update(kwargs)
        return build_brief_from_form(**data)


class FormTest(BaseCase):
    def test_explicit_style(self):
        brief = self.form()
        self.assertEqual(brief.scenario, "style")
        self.assertEqual(brief.style, "水彩")
        self.assertEqual(brief.hard_requirements, ["no_face_change", "no_text"])
        self.assertEqual(brief.max_images, 2)

    def test_empty_goal_filled(self):
        brief = self.form(goal="")
        self.assertIn("把这张图改成水彩", brief.extra["extra_text"])
        self.assertEqual(brief.goal, "把这张图改成水彩")

    def test_missing_input(self):
        with self.assertRaises(AgentUIError) as ctx:
            self.form(input_path=None)
        self.assertIn("上传", str(ctx.exception))

    def test_no_style_no_goal(self):
        with self.assertRaises(AgentUIError) as ctx:
            self.form(goal="", style="")
        self.assertIn("选择风格", str(ctx.exception))

    def test_unknown_style(self):
        with self.assertRaises(BriefError) as ctx:
            self.form(goal="", style="不存在的风格", style_names=["水彩"])
        self.assertIn("不存在", str(ctx.exception))

    def test_extra_text(self):
        brief = self.form(extra="暖色胶片")
        self.assertEqual(brief.extra["extra_text"], "暖色胶片")

        fallback = self.form(goal="把这张图改成水彩，暖色胶片", extra="")
        self.assertEqual(fallback.extra["extra_text"], "把这张图改成水彩，暖色胶片")


class ComposeFormTest(BaseCase):
    """A2-2a：表单层生成 compose Brief。"""

    def setUp(self):
        super().setUp()
        self.image2 = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (30, 60, 90)).save(self.image2)

    def compose_form(self, **kwargs):
        data = {
            "goal": "把主角和卡皮巴拉合成到雨夜街头",
            "style": "",
            "hard_labels": [],
            "extra": "",
            "max_images": 2,
            "input_path": None,
            "input_paths": [str(self.image), str(self.image2)],
            "scenario": "多元素合成",
            "style_names": ["水彩"],
        }
        data.update(kwargs)
        return build_brief_from_form(**data)

    def test_compose_two_inputs(self):
        brief = self.compose_form()
        self.assertEqual(brief.scenario, "compose")
        self.assertEqual(len(brief.inputs), 2)
        self.assertEqual(brief.style, "")
        self.assertEqual(brief.max_images, 1)
        self.assertIn("雨夜街头", brief.extra["compose_prompt"])

    def test_compose_requires_goal(self):
        with self.assertRaises(AgentUIError) as ctx:
            self.compose_form(goal="", style="水彩")
        self.assertIn("合成什么", str(ctx.exception))

    def test_compose_input_limit(self):
        four = [str(self.image), str(self.image2), str(self.image), str(self.image2)]
        with self.assertRaises(AgentUIError) as ctx:
            self.compose_form(input_paths=four)
        self.assertIn("1–3 张", str(ctx.exception))

    def test_compose_extra_goes_into_prompt(self):
        brief = self.compose_form(extra="电影感")
        self.assertIn("电影感", brief.extra["compose_prompt"])
        self.assertIn("雨夜街头", brief.extra["compose_prompt"])

    def test_compose_style_empty_ok(self):
        brief = self.compose_form(
            goal="把主角合成到雨夜街头",
            input_paths=[str(self.image)],
            style="",
        )
        self.assertEqual(brief.scenario, "compose")
        self.assertEqual(brief.style, "")


HOTSPOT_FIXTURE = {
    "id": "h1",
    "event": "GEN vs BLG",
    "source": "B站",
    "style": "水彩",
    "meme_point": "萌宠对峙",
    "role": "两只猫",
    "scene": "电竞舞台",
    "elements": ["键盘", "耳机"],
}


class HotspotFormTest(BaseCase):
    """A2-3b1：hotspot_id 绑定候选，不覆盖用户原话。"""

    def setUp(self):
        super().setUp()
        self.image2 = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (30, 60, 90)).save(self.image2)

    def form(self, **kwargs):
        data = {
            "goal": "",
            "style": "",
            "hard_labels": [],
            "extra": "",
            "max_images": 1,
            "input_path": None,
            "input_paths": [str(self.image), str(self.image2)],
            "scenario": "多元素合成",
            "style_names": ["水彩"],
            "hotspot_id": "h1",
        }
        data.update(kwargs)
        return build_brief_from_form(**data)

    def test_hotspot_fills_empty_goal(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            brief = self.form(goal="")

        self.assertEqual(brief.hotspot["event"], "GEN vs BLG")
        self.assertIn("GEN vs BLG", brief.goal)
        self.assertIn("GEN vs BLG", brief.extra["compose_prompt"])

    def test_hotspot_keeps_user_goal(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            brief = self.form(goal="我自己写的画面")

        self.assertEqual(brief.goal, "我自己写的画面")
        self.assertEqual(brief.hotspot["event"], "GEN vs BLG")

    def test_hotspot_fills_style_and_extra(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            brief = self.form(style="", extra="")

        self.assertEqual(brief.style, "水彩")
        self.assertIn("萌宠对峙", brief.extra["compose_prompt"])

    def test_hotspot_missing_raises(self):
        with patch("agent.hotspot.get_candidate", return_value=None):
            with self.assertRaises(AgentUIError) as ctx:
                self.form(hotspot_id="nope")
        self.assertIn("热点不存在", str(ctx.exception))


DIRECTIONS = [
    {
        "id": "faithful",
        "label": "还原热点",
        "goal": "围绕热点「GEN vs BLG」创作一张有传播点的图，风格：水彩",
        "extra": "萌宠对峙",
    },
    {
        "id": "contrast",
        "label": "反差喜剧",
        "goal": "围绕「GEN vs BLG」做反差：让主角做与预期相反的动作",
        "extra": "萌宠对峙；夸张但不丑化",
    },
    {
        "id": "poster",
        "label": "传播海报",
        "goal": "围绕「GEN vs BLG」做海报式构图：主角居中、场景做背景",
        "extra": "萌宠对峙；画面不要求文字",
    },
]


def copy_directions():
    return [dict(item) for item in DIRECTIONS]


class HotspotFlowTest(BaseCase):
    """A2-4：热点起稿 / 方向切换 / 计划接线。"""

    def test_hotspot_apply_fills_empty_fields(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            with patch("agent.hotspot.suggest_directions", side_effect=lambda *a, **k: copy_directions()):
                with patch("agent.ui._style_names", return_value=["水彩"]):
                    update, goal, style, extra, hint, _ = ui._on_hotspot_apply("h1", "", "", "")

        self.assertEqual(update["choices"], ["还原热点", "反差喜剧", "传播海报"])
        self.assertEqual(update["value"], "还原热点")
        self.assertTrue(update["visible"])
        self.assertIn("GEN vs BLG", goal)
        self.assertEqual(style, "水彩")
        self.assertTrue(extra.strip())
        self.assertIn("还原热点", hint)

    def test_hotspot_apply_keeps_user_text(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            with patch("agent.hotspot.suggest_directions", side_effect=lambda *a, **k: copy_directions()):
                with patch("agent.ui._style_names", return_value=["水彩"]):
                    _, goal, style, extra, _, _ = ui._on_hotspot_apply(
                        "h1", "我自己写的画面", "油画", "我自己写的补充"
                    )

        self.assertEqual(goal, "我自己写的画面")
        self.assertEqual(style, "油画")
        self.assertEqual(extra, "我自己写的补充")

    def test_direction_change_overwrites_goal_and_extra(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            with patch("agent.hotspot.suggest_directions", side_effect=lambda *a, **k: copy_directions()):
                with patch("agent.ui._style_names", return_value=["水彩"]):
                    goal, extra, hint = ui._on_direction_change(
                        "h1", "反差喜剧", "旧目标", "油画", "旧补充"
                    )

        self.assertEqual(goal, DIRECTIONS[1]["goal"])
        self.assertEqual(extra, DIRECTIONS[1]["extra"])
        self.assertEqual(hint.count("反差喜剧"), 1)

    def test_hotspot_missing_raises(self):
        with patch("agent.hotspot.get_candidate", return_value=None):
            with self.assertRaises(AgentUIError) as ctx:
                ui._hotspot_values("nope", None, "", "", "")
            with self.assertRaises(gr.Error):
                ui._on_hotspot_apply("nope", "", "", "")
        self.assertIn("热点不存在", str(ctx.exception))

    def test_on_plan_passes_hotspot_id(self):
        with patch("agent.hotspot.get_candidate", return_value=dict(HOTSPOT_FIXTURE)):
            with patch("agent.ui.build_brief_from_form", wraps=build_brief_from_form) as spy:
                with patch("agent.ui.AgentRuntime") as runtime_cls:
                    with patch("agent.ui.format_plan", return_value="PLAN"):
                        runtime_cls.return_value.prepare.return_value = {}
                        ui._on_plan(
                            "多元素合成",
                            None,
                            [str(self.image)],
                            "",
                            [],
                            "把主角合成到雨夜街头",
                            "",
                            1,
                            True,
                            "h1",
                        )

        self.assertEqual(spy.call_args.kwargs["hotspot_id"], "h1")


    def test_scene_updates_color(self):
        # 99 号：去掉 mode_radio → 6 个值：input, files, hint, style, max_images, goal
        updates = ui.scene_updates(ui.SCENE_COLOR, [("水彩", "水彩")], "水彩")
        self.assertEqual(len(updates), 6)
        self.assertTrue(updates[0]["visible"])
        self.assertFalse(updates[1]["visible"])
        self.assertFalse(updates[3]["visible"])
        self.assertEqual(updates[4]["value"], 1)
        self.assertFalse(updates[4]["interactive"])
        self.assertIn("调色", updates[5]["label"])

    def test_scene_updates_meme(self):
        updates = ui.scene_updates(ui.SCENE_MEME, [("水彩", "水彩")], "水彩")
        self.assertFalse(updates[0]["visible"])
        self.assertTrue(updates[1]["visible"])
        self.assertTrue(updates[2]["visible"])
        self.assertEqual(updates[4]["value"], 2)
        self.assertIn("梗图", updates[5]["label"])


class SceneLabelTest(unittest.TestCase):
    """A2-6：第 5 个场景 + 标签随场景变。"""

    def test_scene_updates_element(self):
        updates = ui.scene_updates(ui.SCENE_ELEMENT, [("水彩", "水彩")], "水彩")
        self.assertTrue(updates[0]["visible"])
        self.assertIn("元素", updates[0]["label"])
        self.assertFalse(updates[1]["visible"])
        self.assertIn("choices", updates[3])
        self.assertEqual(updates[3]["value"], "水彩")
        self.assertEqual(updates[4]["value"], 1)
        self.assertFalse(updates[4]["interactive"])

    def test_scene_updates_labels_color_meme(self):
        color = ui.scene_updates(ui.SCENE_COLOR, [("水彩", "水彩")], "水彩")
        self.assertIn("调色", color[0]["label"])
        meme = ui.scene_updates(ui.SCENE_MEME, [("水彩", "水彩")], "水彩")
        self.assertIn("1–2", meme[1]["label"])


    def test_style_visibility_restored_by_scene(self):
        choices = [("3D皮克斯", "3D皮克斯"), ("水彩", "水彩")]

        def ups(scene):
            return ui.scene_updates(scene, choices, "3D皮克斯")

        for scene in (ui.SCENE_STYLE, ui.SCENE_COMPOSE, ui.SCENE_ELEMENT):
            self.assertTrue(ups(scene)[3].get("visible"), scene)
        for scene in (ui.SCENE_COLOR, ui.SCENE_MEME):
            self.assertFalse(ups(scene)[3].get("visible"), scene)

        self.assertIn("必选", ups(ui.SCENE_STYLE)[3].get("label"))
        self.assertIn("可留空", ups(ui.SCENE_COMPOSE)[3].get("label"))
        self.assertIn("换画风", ups(ui.SCENE_ELEMENT)[3].get("label"))

        self.assertIn("3D皮克斯", [value for _, value in ups(ui.SCENE_STYLE)[3]["choices"]])
        self.assertIn("3D皮克斯", [value for _, value in ups(ui.SCENE_ELEMENT)[3]["choices"]])
        self.assertIn(
            ui.COMPOSE_STYLE_CHOICE[1],
            [value for _, value in ups(ui.SCENE_COMPOSE)[3]["choices"]],
        )


class SceneSwitchTest(unittest.TestCase):
    """A3-7：切场景只清「自动填入」的描述，图区限高。"""

    choices = [("水彩", "水彩")]

    def test_scene_change_clears_auto_goal(self):
        values = ui._on_scene_change(
            ui.SCENE_COMPOSE, self.choices, "水彩", "把这张图改成水彩", "把这张图改成水彩"
        )
        # 99 号：去掉 mode_radio → goal 在 [5]、auto_goal 在 [6]
        self.assertEqual(values[5]["value"], "")
        self.assertEqual(values[6]["value"], "")

    def test_scene_change_keeps_manual_text(self):
        values = ui._on_scene_change(
            ui.SCENE_COLOR, self.choices, "水彩", "A", "A 但要暖色"
        )
        self.assertNotEqual(values[5].get("value"), "")
        self.assertEqual(values[6]["value"], "A")

    def test_scene_change_returns_seven(self):
        values = ui._on_scene_change(ui.SCENE_STYLE, self.choices, "水彩")
        self.assertEqual(len(values), 7)

    def test_image_widgets_have_height(self):
        with gr.Blocks():
            parts = build_agent_tab()
        self.assertEqual(parts["final"].label, "成品")
        self.assertEqual(parts["final"].height, 420)
        self.assertEqual(parts["compare"].label, "原图 / 成品对照")
        self.assertEqual(parts["compare"].height, 360)


class ColorMemeFormTest(BaseCase):
    """A2-5：表单层支持智能调色与梗图。"""

    def setUp(self):
        super().setUp()
        self.image2 = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (30, 60, 90)).save(self.image2)

    def test_build_brief_color(self):
        brief = build_brief_from_form(
            goal="调暖一点",
            style="水彩",
            hard_labels=[],
            extra="",
            max_images=3,
            input_path=str(self.image),
            scenario=ui.SCENE_COLOR,
            style_names=["水彩"],
        )
        self.assertEqual(brief.scenario, "color")
        self.assertEqual(brief.max_images, 1)
        self.assertEqual(brief.style, "")
        self.assertEqual(brief.mode, "标准")

    def test_build_brief_meme(self):
        brief = build_brief_from_form(
            goal="做一张双人梗图",
            style="电影感",
            hard_labels=["不加字"],
            extra="",
            max_images=2,
            input_paths=[str(self.image), str(self.image2)],
            scenario=ui.SCENE_MEME,
            style_names=["电影感"],
        )
        self.assertEqual(brief.scenario, "meme")
        self.assertEqual(len(brief.inputs), 2)
        self.assertEqual(brief.max_images, 2)
        self.assertIn("做一张双人梗图", brief.extra["compose_prompt"])


    def test_build_brief_element(self):
        brief = build_brief_from_form(
            goal="保持造型，换成水彩",
            style="水彩",
            hard_labels=[],
            extra="",
            max_images=3,
            input_path=str(self.image),
            scenario=ui.SCENE_ELEMENT,
            style_names=["水彩"],
        )
        self.assertEqual(brief.scenario, "element")
        self.assertEqual(brief.max_images, 1)
        self.assertEqual(brief.mode, "标准")
        self.assertEqual(brief.style, "水彩")


class BeginnerTest(unittest.TestCase):
    """A3-1：示例一键起稿 + 三问起稿。"""

    def test_load_example_paths(self):
        updates = ui.load_example()
        self.assertEqual(len(updates), 8)  # 99 号：去掉 mode_radio
        self.assertTrue(str(updates[1]["value"]).endswith("assets\\samples\\style_sample_portrait.jpg")
                        or str(updates[1]["value"]).endswith("assets/samples/style_sample_portrait.jpg"))
        self.assertTrue(Path(updates[1]["value"]).is_file())
        self.assertIn("3D 皮克斯", updates[6]["value"])

    def test_compose_goal_style(self):
        data = ui.compose_goal_from_answers("style", "水彩", "一只柯基", "3D皮克斯")
        self.assertEqual(data["scenario"], "风格化")
        self.assertIn("一只柯基", data["goal"])
        self.assertIn("水彩", data["goal"])

    def test_compose_goal_color_ignores_style(self):
        data = ui.compose_goal_from_answers("color", "水彩", "雨夜街头", "3D皮克斯")
        self.assertEqual(data["scenario"], "智能调色")
        self.assertEqual(data["style"], "")
        self.assertIn("轻修", data["goal"])

    def test_compose_goal_empty_subject(self):
        data = ui.compose_goal_from_answers("meme", "水彩", "  ", "3D皮克斯")
        self.assertIn("这张图", data["goal"])
        with self.assertRaises(AgentUIError) as ctx:
            ui.compose_goal_from_answers("no.such", "水彩", "一只猫", "3D皮克斯")
        self.assertIn("不认识的起稿类型", str(ctx.exception))


    def test_copilot_color_style_value_valid(self):
        choices = [("3D皮克斯", "3D皮克斯"), ("水彩", "水彩")]
        u = ui._on_copilot("color", "水彩", "一只猫", choices, "3D皮克斯")
        # 99 号：8 个值 → [4] style, [5] max_images, [6] goal, [7] auto_goal
        self.assertEqual(len(u), 8)
        value = u[4].get("value")
        if value is not None:
            self.assertIn(value, {"3D皮克斯", "水彩"})
        self.assertIn("一只猫", u[6]["value"])

    def test_copilot_style_value_applied(self):
        choices = [("3D皮克斯", "3D皮克斯"), ("水彩", "水彩")]
        u = ui._on_copilot("style", "水彩", "一只猫", choices, "3D皮克斯")
        self.assertEqual(u[4]["value"], "水彩")


class FormatTest(BaseCase):
    def card(self) -> dict:
        return {
            "summary": "风格化｜风格：水彩｜1 张输入｜预算 ¥1.00 / 2 张",
            "steps": [
                {"id": "style", "title": "按「水彩」渲染", "detail": "1 张输入；补充：暖色胶片", "status": "pending"},
                {"id": "critic", "title": "检查硬要求", "detail": "不改脸、不加字", "status": "pending"},
                {"id": "deliver", "title": "保存成品", "detail": "写入 outputs/", "status": "pending"},
            ],
            "estimate": {"images": 1, "cost_cny": 0.12, "latency_s": (20, 90)},
            "budget": {"max_images": 2, "max_cost_cny": 1.0, "max_seconds": 180},
        }

    def test_format_plan(self):
        text = format_plan(self.card())
        self.assertIn("计划", text)
        self.assertIn("1. 按「水彩」渲染", text)
        self.assertNotIn("轻量", text)
        self.assertNotIn("彻底", text)
        self.assertIn("3. 保存成品", text)
        self.assertIn("¥0.12", text)
        self.assertIn("20–90", text)

    def test_format_plan_with_concept(self):
        # 99 号：有创意概念时，计划卡最前面先亮「创意 + 画面」
        card = self.card()
        card["concept"] = {
            "title": "机械打工犬",
            "hook": "被裁的柴犬蹲在霓虹雨夜等一单外卖",
            "visual": "便利店门口，胸口电量屏只剩 1%",
        }
        text = format_plan(card)
        self.assertTrue(text.startswith("**创意**：《机械打工犬》—— 被裁的柴犬蹲在霓虹雨夜等一单外卖"))
        self.assertIn("> 画面：便利店门口，胸口电量屏只剩 1%", text)
        self.assertLess(text.index("创意"), text.index("**计划**"))

    def test_format_plan_without_concept_starts_with_plan(self):
        text = format_plan(self.card())
        self.assertTrue(text.startswith("**计划**"))

    def test_format_meta_shows_prompt_source(self):
        base = {
            "run_id": "agent_x",
            "images_used": 1,
            "status": "done",
            "final": "a.jpg",
            "cost_used_cny": 0.12,
            "seconds": 2.3,
            "mock": True,
        }
        self.assertIn("提示词 AI 改写", format_meta({**base, "prompt_source": "llm"}))
        self.assertIn("提示词 规则模板", format_meta({**base, "prompt_source": "rule"}))

    def test_plan_warns_unreliable_style(self):
        text = format_plan({"summary": "风格化", "steps": [], "style": "国风工笔", "has_input": True})
        self.assertIn("不稳", text)

    def test_plan_silent_for_ok_style(self):
        text = format_plan({"summary": "风格化", "steps": [], "style": "水彩", "has_input": True})
        self.assertNotIn("不稳", text)
        self.assertNotIn("波动", text)

    def test_format_summary_done(self):
        summary = {
            "status": "done",
            "images_used": 2,
            "attempts": [
                {"attempt": 1, "passed": False, "score": None},
                {"attempt": 2, "passed": True, "score": 4.2},
            ],
            "verdict": {"method": "mock"},
            "final": "C:/tmp/agent_abc_水彩.jpg",
            "mock": True,
            "error": "",
        }
        text = format_summary(summary)
        self.assertIn("完成", text)
        self.assertIn("生成", text)
        self.assertIn("agent_abc_水彩.jpg", text)
        self.assertIn("演练", text)
        self.assertIn("4.2", text)

    def test_format_summary_failed(self):
        summary = {
            "status": "failed",
            "images_used": 2,
            "attempts": [{"attempt": 1, "passed": False}],
            "verdict": {"hard_fails": ["no_text"]},
            "final": "",
            "mock": True,
            "error": "评审未通过：不加字",
        }
        text = format_summary(summary)
        self.assertIn("**未通过**", text)
        self.assertIn("评审未通过", text)
        self.assertIn("不加字", text)

    def test_gallery_paths(self):
        present = self.tmp / "attempt_1.jpg"
        Image.new("RGB", (32, 32), (10, 20, 30)).save(present)
        summary = {
            "attempts": [
                {"attempt": 1, "image": str(present)},
                {"attempt": 2, "image": str(self.tmp / "missing.jpg")},
            ]
        }
        self.assertEqual(gallery_paths(summary), [str(present)])

    def test_format_meta(self):
        summary = {
            "run_id": "run_123",
            "images_used": 2,
            "cost_used_cny": 0.24,
            "seconds": 3.5,
            "mock": False,
        }
        text = format_meta(summary)
        self.assertIn("run_123", text)
        self.assertIn("2 张", text)
        self.assertIn("¥0.24", text)
        self.assertIn("真实", text)

        summary["mock"] = True
        self.assertIn("演练", format_meta(summary))

    def test_format_summary_local_color(self):
        summary = {
            "status": "done",
            "images_used": 0,
            "final": str(self.tmp / "x.jpg"),
            "verdict": {"method": "mock"},
            "mock": True,
        }
        text = format_summary(summary)
        self.assertIn("本地处理 1 张", text)
        self.assertNotIn("生成 0 张", text)

    def test_format_summary_api_images(self):
        summary = {
            "status": "done",
            "images_used": 2,
            "final": "C:/tmp/a.jpg",
            "verdict": {"method": "score"},
            "mock": False,
        }
        self.assertIn("生成 2 张", format_summary(summary))

    def test_explain_failure_budget(self):
        title, _, cues = explain_failure({"error": "超出预算：最多 1 张"})
        self.assertEqual(title, "预算不够")
        self.assertIn("减少张数", cues)
        self.assertNotIn("换轻量", cues)  # 99 号：没有档位可换了

    def test_explain_failure_hard_fail(self):
        title, _, cues = explain_failure({"verdict": {"hard_fails": ["no_face_change"]}})
        self.assertEqual(title, "脸变了")
        self.assertIn("勾上「不改脸」", cues)

    def test_explain_failure_default(self):
        title, _, _ = explain_failure({})
        self.assertEqual(title, "没过评审")


class ChatWiringTest(unittest.TestCase):
    """A4-1-fix：Enter 与「发送」必须共用同一个处理函数；A4-3 三个欢迎 chip 也走它。"""

    def test_chat_enter_and_button_share_handler(self):
        with gr.Blocks() as demo:
            parts = build_agent_tab()

        handlers = [
            dep for dep in demo.fns.values()
            if dep.fn is ui._on_chat
            and getattr(dep, "outputs", None) is not None
            and list(dep.outputs)[:2] == [parts["chatbot"], parts["chat_in"]]
        ]
        # 发送 + 回车
        self.assertGreaterEqual(len(handlers), 2)
        self.assertEqual(len(handlers), 2)

        # A5-1：三个 chip 改走体验脚本（_bind_guided 包一层，返回 16 个输出；130 号追加细节清单）
        guided = [
            dep for dep in demo.fns.values()
            if getattr(dep.fn, "__qualname__", "").startswith("_bind_guided")
        ]
        self.assertEqual(len(guided), 3)
        for dep in guided:
            self.assertEqual(len(list(dep.outputs)), 16)

    def test_chat_strips_whitespace(self):
        head = ui._on_chat("  \n ", [], "", True)
        self.assertEqual(head[:2], ([], ""))


class ChatWorkbenchTest(unittest.TestCase):
    """A4-2：对话即工作台 —— 出计划气泡 / 确认按钮初始隐藏。"""

    def test_chat_creates_plan_bubble(self):
        image = Path(__file__).resolve().parent.parent / "assets" / "samples" / "style_sample_corgi.jpg"
        self.assertTrue(image.is_file())
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)

        def factory(**kwargs):
            return AgentRuntime(
                runs_root=tmp / "runs", outputs_dir=tmp / "outputs", mock=kwargs.get("mock", True)
            )

        with patch("agent.ui.AgentRuntime", side_effect=factory):
            history, _, go, tune, state, *_ = ui._on_chat(
                "做一张水彩", [], "风格化", True, str(image)
            )

        text = "\n".join(str(item.get("content") or "") for item in history)
        self.assertIn("我打算这么干", text)
        self.assertTrue(go["visible"])
        self.assertFalse(tune["visible"])
        self.assertTrue(state.get("session"))

    def test_chat_go_button_hidden_initially(self):
        with gr.Blocks():
            parts = build_agent_tab()
        self.assertFalse(parts["chat_go"].visible)
        self.assertFalse(parts["chat_tune"].visible)


class ChatVisualTest(unittest.TestCase):
    """A4-3 视觉重构：空状态、圆形发送钮、参数抽屉默认关闭。"""

    def test_chat_empty_hidden_after_message(self):
        result = ui._on_chat("你好", [], "风格化", True)
        self.assertIs(result[5]["visible"], False)

    def test_chat_send_button_exists(self):
        with gr.Blocks():
            parts = build_agent_tab()
        self.assertEqual(parts["chat_send"].elem_id, "agent_send")
        self.assertEqual(parts["chat_send"].value, "➤")
        # 清空已移出输入行（挪进参数抽屉），输入行里只剩 📎 + 输入框 + ➤
        source = Path(ui.__file__).read_text(encoding="utf-8")
        self.assertLess(
            source.index('elem_id="agent_params"'), source.index("chat_clear = gr.Button")
        )

    def test_params_panel_hidden_by_default(self):
        with gr.Blocks():
            parts = build_agent_tab()
        self.assertIs(parts["params"].visible, False)
        self.assertEqual(parts["params"].elem_id, "agent_params")

    def test_a47_hero_and_send_button(self):
        # A4-7：空白页 hero + 居中输入卡片 + 发送钮上箭头
        source = Path(ui.__file__).read_text(encoding="utf-8")
        self.assertIn("今天想创作点什么？", source)
        self.assertIn("描述你想做的图，或问问功能怎么用…", source)
        self.assertIn('#agent_send::after{content:"↑"', source)
        self.assertIn("#agent_chat_col:has(#agent_empty)", source)
        self.assertIn("width:min(660px, 92%)", source)


class AgentMemoryTest(unittest.TestCase):
    """A4-4/A4-5：左侧「创作记忆」栏 —— 图墙 / 记忆结构 / 12 条裁剪 / 新对话清空。"""

    def test_side_col_exists(self):
        with gr.Blocks():
            parts = build_agent_tab()

        self.assertIsInstance(parts["new_chat"], gr.Button)
        self.assertEqual(parts["new_chat"].value, "＋ 新对话")
        # A4-5：记忆从 Radio 换成两列缩略图墙
        self.assertIsInstance(parts["memory_list"], gr.Gallery)
        self.assertEqual(parts["memory_list"].columns, 2)
        self.assertEqual(parts["memory_list"].elem_id, "agent_memory")
        self.assertFalse(parts["memory_list"].allow_preview)
        self.assertIsInstance(parts["memory_hint"], gr.Markdown)
        self.assertEqual(parts["memory_hint"].value, ui.MEMORY_HINT_EMPTY)
        self.assertIsInstance(parts["memory_store"], gr.BrowserState)

    def test_memory_record_shape(self):
        record = ui._memory_record(
            {
                "scenario": "style",
                "style": "国风工笔",
                "mode": "轻量",
                "hards": ["no_face_change"],
                "goal": "把毕业照改成国风工笔，保留五官",
            },
            "runs/a/attempt_1.jpg",
            [
                {"role": "user", "content": "做一张国风工笔"},
                {"role": "assistant", "content": "我打算这么干：…"},
            ],
        )

        for key in ("id", "label", "ts", "scenario", "style", "mode", "hards", "goal", "concept", "image", "messages"):
            self.assertIn(key, record)
        # 只存路径与文字：没有图片二进制（99 号：多了 concept）
        self.assertEqual(len(record), 11)
        self.assertEqual(record["mode"], "标准")
        self.assertEqual(record["concept"], {})
        self.assertEqual(record["image"], "runs/a/attempt_1.jpg")
        self.assertLessEqual(len(record["label"]), 24)
        self.assertTrue(record["label"].startswith("国风工笔 · "))
        self.assertEqual([item["role"] for item in record["messages"]], ["user", "assistant"])

        # Gradio 6 回传的 content 是 [{type:text, text:…}] 分片，也要能压回纯文本
        parts = ui._memory_record(
            {"scenario": "style", "style": "水彩", "goal": "做一张水彩头像"},
            "runs/b.jpg",
            [{"role": "user", "content": [{"type": "text", "text": "做一张水彩头像"}]}],
        )
        self.assertEqual(parts["messages"], [{"role": "user", "content": "做一张水彩头像"}])

    def test_memory_capped_at_12(self):
        memory = []
        for index in range(15):
            memory = ui._memory_push(
                memory,
                ui._memory_record(
                    {"scenario": "style", "style": f"风格{index}", "goal": f"需求{index}"},
                    f"runs/{index}.jpg",
                    [],
                ),
            )

        self.assertEqual(len(memory), 12)
        self.assertEqual(memory[0]["style"], "风格14")  # 最新在最前
        self.assertEqual(memory[-1]["style"], "风格3")  # 超出丢尾部
        self.assertEqual(len(ui._memory_choices(memory)), 12)

    def test_new_chat_clears(self):
        chatbot, state, empty, go, tune, chat_in, tune_box = ui._on_new_chat()

        self.assertEqual(chatbot, [])
        self.assertEqual(state, {})
        self.assertIs(empty["visible"], True)
        self.assertIs(go["visible"], False)
        self.assertIs(tune["visible"], False)
        self.assertEqual(chat_in, "")
        # 130 号：左栏细节清单回到空态
        self.assertIn(ui.TUNE_EMPTY, tune_box)

    def _wall_memory(self, tmp):
        """两条能上墙的记忆 + 一条图片已丢失的记忆。"""
        paths = []
        for name in ("a.jpg", "b.jpg"):
            path = Path(tmp) / name
            Image.new("RGB", (8, 8), (200, 120, 90)).save(path, "JPEG")
            paths.append(str(path))
        memory = [
            ui._memory_record(
                {"scenario": "style", "style": "水彩", "goal": "做一张水彩头像"}, paths[0], []
            ),
            ui._memory_record(
                {"scenario": "style", "style": "国风", "mode": "彻底", "goal": "把毕业照改成国风工笔"},
                paths[1],
                [],
            ),
            ui._memory_record(
                {"scenario": "style", "style": "丢失", "goal": "图片文件已删"}, str(Path(tmp) / "nope.jpg"), []
            ),
        ]
        return memory, paths

    def test_memory_wall_items_and_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory, paths = self._wall_memory(tmp)

            # 文件不存在的记录不上墙，下标与 Gallery 一一对应
            self.assertEqual(len(ui._memory_records(memory)), 2)
            items = ui._memory_items(memory)
            self.assertEqual(items[0], (paths[0], "水彩 · 做一张水彩头像"))
            self.assertTrue(items[1][1].startswith("国风 · "))
            self.assertEqual(ui._memory_title(items), "创作记忆 · 2")
            self.assertEqual(ui._memory_title([]), "创作记忆")

            # 空态：图墙为空、只有文案
            empty_items, hint = ui._memory_bootstrap([])
            self.assertEqual(empty_items["value"], [])
            self.assertIs(hint["visible"], True)
            filled, hidden = ui._memory_bootstrap(memory)
            self.assertEqual(len(filled["value"]), 2)
            self.assertIs(hidden["visible"], False)

    def test_pick_memory_by_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory, paths = self._wall_memory(tmp)

            class Evt:
                index = 1

            out = ui._on_pick_memory(Evt(), memory)

            # 10 个值：对话 + 3 个显隐 + 4 个表单回填 + chat_state + 细节清单（133）
            self.assertEqual(len(out), 10)
            messages = out[0]
            self.assertEqual(messages[-1]["content"][0]["path"], paths[1])
            self.assertIs(out[1]["visible"], False)  # 空状态收起
            self.assertIs(out[2]["visible"], True)  # 微调按钮出现
            self.assertIs(out[3]["visible"], False)  # 确认按钮不出现（不自动重跑）
            self.assertEqual(out[5]["value"], "国风")
            self.assertEqual(out[7]["value"], "把毕业照改成国风工笔")
            # 133：还原同时写回 chat_state（给 🎨 风格 / 🖼 原图 用）并刷新细节清单
            self.assertEqual(out[8]["intent"]["style"], "国风")
            self.assertEqual(out[8]["style"], "国风")
            self.assertEqual(out[8]["image"], paths[1])
            self.assertIn("国风", out[9])
            # 记忆本身没被改动
            self.assertEqual([item["style"] for item in memory], ["水彩", "国风", "丢失"])

    def test_pick_memory_out_of_range(self):
        class Evt:
            index = 5

        out = ui._on_pick_memory(Evt(), [])
        self.assertEqual(len(out), 10)
        self.assertTrue(all(item.get("visible") is None for item in out[1:4]))

    def test_memory_label_prefers_concept_title(self):
        # 99 号：有创意名时，创作记忆的标签用创意名
        record = ui._memory_record(
            {
                "scenario": "style",
                "style": "赛博朋克",
                "goal": "把这张图改成赛博朋克",
                "concept": {"title": "机械打工犬", "hook": "等一单外卖", "visual": "霓虹雨夜"},
            },
            "runs/c.jpg",
            [],
        )
        self.assertEqual(record["label"], "机械打工犬 · 把这张图改成赛博朋克")
        self.assertEqual(ui._memory_caption(record), "机械打工犬 · 把这张图改成赛博朋克")

    def test_restore_old_record_without_mode(self):
        # 旧记录没有 concept、mode 还是旧的「轻量」→ 也能还原，不回填档位
        out = ui._restore_from_record(
            {"scenario": "style", "style": "水彩", "mode": "轻量", "goal": "做一张水彩头像", "messages": []}
        )
        self.assertEqual(len(out), 10)
        self.assertEqual(out[5]["value"], "水彩")
        self.assertEqual(out[7]["value"], "做一张水彩头像")


class TabTest(unittest.TestCase):
    def test_build_tab(self):
        with gr.Blocks():
            parts = build_agent_tab()

        # A4-3 视觉重构：删 chat_head、增 chat_empty/3 个 chip/params/params_close
        # 24 + 1 + 6 + 3 - 1 + 6 = 39
        # A4-4 创作记忆栏：再增 new_chat / memory_list / memory_hint / memory_store
        # 39 + 4 = 43；99 号去掉 mode_radio → 42；125 号加 agent_hint → 43
        # 130 号加 tune_box / tune_go_style / tune_go_img / tune_go_more → 47
        # 131 号加 send_fn / send_inputs / send_outputs / confirm_fn / confirm_inputs /
        # confirm_outputs → 53
        self.assertEqual(len(parts), 53)
        for key in ("tune_box", "tune_go_style", "tune_go_img", "tune_go_more"):
            self.assertIn(key, parts)
        self.assertNotIn("mode", parts)
        self.assertIsInstance(parts["agent_hint"], gr.Markdown)
        self.assertIsInstance(parts["scene"], gr.Radio)
        self.assertIsInstance(parts["compose_files"], gr.File)
        self.assertIsInstance(parts["hotspot"], gr.Dropdown)
        self.assertIsInstance(parts["hotspot_apply"], gr.Button)
        self.assertIsInstance(parts["direction"], gr.Radio)
        self.assertIsInstance(parts["hotspot_hint"], gr.Markdown)
        self.assertIsInstance(parts["input"], gr.Image)
        self.assertIsInstance(parts["style"], gr.Dropdown)
        self.assertIsInstance(parts["hard"], gr.CheckboxGroup)
        self.assertIsInstance(parts["max_images"], gr.Slider)
        self.assertIsInstance(parts["mock"], gr.Checkbox)
        self.assertIsInstance(parts["plan_btn"], gr.Button)
        self.assertIsInstance(parts["session"], gr.State)

    def test_chat_ui_present(self):
        with gr.Blocks():
            parts = build_agent_tab()

        self.assertIsInstance(parts["chatbot"], gr.Chatbot)
        # A4-3：chat_head 删了，文案挪进空状态（3 个 chip + 空状态容器）
        self.assertIsInstance(parts["chat_empty"], gr.Column)
        self.assertTrue(parts["chat_empty"].visible)
        self.assertEqual(parts["chip1"].value, "做一张水彩头像")
        self.assertEqual(parts["chip3"].value, "把这张图调成电影感")
        self.assertIsInstance(parts["chat_in"], gr.Textbox)

    def test_runtime_limit(self):
        ui._RUNTIMES.clear()
        self.addCleanup(ui._RUNTIMES.clear)
        for index in range(51):
            remember_runtime(f"s{index}", object())
        self.assertEqual(len(ui._RUNTIMES), 50)
        self.assertNotIn("s0", ui._RUNTIMES)
        self.assertIn("s50", ui._RUNTIMES)
        self.assertIsNone(runtime_for_session("s0"))


class SceneUpdatesTest(unittest.TestCase):
    def test_scene_updates_compose(self):
        updates = ui.scene_updates(ui.SCENE_COMPOSE, [("水彩", "水彩")], "水彩")
        self.assertEqual(len(updates), 6)
        self.assertFalse(updates[0]["visible"])
        self.assertTrue(updates[1]["visible"])
        self.assertTrue(updates[2]["visible"])
        self.assertEqual(updates[3]["value"], "")
        self.assertEqual(updates[4]["value"], 1)
        self.assertIn("合成什么", updates[5]["label"])

    def test_scene_updates_style(self):
        updates = ui.scene_updates(ui.SCENE_STYLE, [("水彩", "水彩")], "水彩")
        self.assertTrue(updates[0]["visible"])
        self.assertFalse(updates[1]["visible"])
        self.assertFalse(updates[2]["visible"])
        self.assertEqual(updates[3]["value"], "水彩")
        self.assertEqual(updates[4]["value"], 2)
        self.assertIn("可选", updates[5]["label"])


class FlowTest(BaseCase):
    def test_mock_full_flow(self):
        brief = self.form(max_images=2, style_names=["水彩"])
        runtime = AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=True,
        )
        summary = runtime.run(brief)

        text = format_summary(summary)
        self.assertIn("完成", text)
        self.assertTrue(gallery_paths(summary))
        self.assertTrue(Path(summary["final"]).is_file())

    def test_compose_mock_full_flow(self):
        second = self.tmp / "second.png"
        Image.new("RGB", (128, 128), (30, 60, 90)).save(second)

        brief = build_brief_from_form(
            goal="把主角和卡皮巴拉合成到雨夜街头",
            style="",
            hard_labels=[],
            extra="",
            max_images=2,
            scenario="多元素合成",
            input_paths=[str(self.image), str(second)],
            style_names=["水彩"],
        )
        runtime = AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=True,
        )
        summary = runtime.run(brief)

        self.assertEqual(summary["status"], "done")
        self.assertTrue(Path(summary["final"]).is_file())
        self.assertIn("完成", format_summary(summary))
        self.assertTrue(gallery_paths(summary))

    def test_source_hooks(self):
        source = Path(ui.__file__).read_text(encoding="utf-8")
        self.assertIn("def build_agent_tab", source)
        self.assertIn("HARD_OPTIONS", source)
        self.assertIn("_RUNTIMES", source)


class ChatTweakTest(unittest.TestCase):
    """A4-6：出图之后能接着用嘴改 —— 规则识别 / 参考图选择 / 按钮文案切换。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.source = (
            Path(__file__).resolve().parent.parent / "assets" / "samples" / "style_sample_corgi.jpg"
        )
        self.assertTrue(self.source.is_file())
        # 上一张成品（调色要叠在它上面）
        self.result = self.tmp / "result.jpg"
        Image.new("RGB", (32, 32), (180, 140, 110)).save(self.result, "JPEG")

    def _prev(self, scenario="style", style="水彩", mode="轻量"):
        return {
            "intent": {
                "action": "create",
                "scenario": scenario,
                "style": style,
                "mode": mode,
                "hards": [],
                "goal": "做一张水彩头像",
            },
            "session": "prev",
            "image": str(self.source),
            "plan": "旧计划",
            "result": str(self.result),
        }

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def _text(self, messages):
        return "\n".join(str(item.get("content") or "") for item in messages)

    def test_color_deltas(self):
        self.assertEqual(ui._color_deltas("再暖一点"), {"temperature": 15})
        self.assertEqual(
            ui._color_deltas("亮一点，别太黄"), {"brightness": 12, "temperature": -6}
        )
        self.assertEqual(ui._color_deltas("别太亮"), {})

    def test_tweak_intent_rules(self):
        prev = self._prev()
        color = ui._tweak_intent("再暖一点", prev)
        self.assertEqual((color.action, color.scenario), ("tweak", "color"))
        style = ui._tweak_intent("换成赛博朋克", prev)
        self.assertEqual((style.scenario, style.style), ("style", "赛博朋克"))
        # 99 号：「彻底一点」不再是档位切换（档位取消），不接话改 → 交给问答
        self.assertIsNone(ui._tweak_intent("彻底一点", prev))
        self.assertIsNone(ui._tweak_intent("轻量一点", prev))
        # 「换个创意」：风格不变，让创意总监重想一个概念
        idea = ui._tweak_intent("换个创意", prev)
        self.assertEqual((idea.action, idea.scenario, idea.style), ("tweak", "style", "水彩"))
        # 新建需求与「调成某个风格」不算接话改
        self.assertIsNone(ui._tweak_intent("做一张水彩头像", prev))
        self.assertIsNone(ui._tweak_intent("把这张图调成电影感", prev))

    def test_tweak_intent_inherits_hards(self):
        # 99 号拍板：接话改默认继承上一轮硬要求；明确松绑才去掉
        prev = self._prev()
        prev["hards"] = ["no_text", "no_face_change"]
        style = ui._tweak_intent("换成赛博朋克", prev)
        self.assertEqual(set(style.hards), {"no_text", "no_face_change"})
        # 本句新提到的追加
        more = ui._tweak_intent("换成赛博朋克，保持构图", prev)
        self.assertEqual(set(more.hards), {"no_text", "no_face_change", "keep_composition"})
        # 明确说「可以加字了」→ 去掉 no_text，其余照旧继承
        relaxed = ui._tweak_intent("换成赛博朋克，可以加字了", prev)
        self.assertEqual(set(relaxed.hards), {"no_face_change"})
        # 「不加字」是在强调要求，不是松绑
        emphatic = ui._tweak_intent("换成水彩，不要加字", prev)
        self.assertEqual(set(emphatic.hards), {"no_text", "no_face_change"})

    def test_color_tweak_plans_on_last_result(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(
                "再暖一点", [], "风格化", True, str(self.source), self._prev()
            )

        text = self._text(out[0])
        self.assertIn("色温 +15", text)
        self.assertIn("成品", text)
        self.assertIs(out[2]["visible"], True)
        self.assertEqual(out[2]["value"], "▶ 按这个重出")
        self.assertIs(out[3]["visible"], False)
        # 成品留给下一轮继续叠，原图不被覆盖
        self.assertEqual(out[4]["result"], str(self.result))
        self.assertEqual(out[4]["image"], str(self.source))
        self.assertEqual(out[4]["intent"]["scenario"], "color")

    def test_style_tweak_rerenders_from_original(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(
                "换成赛博朋克", [], "风格化", True, str(self.source), self._prev()
            )

        text = self._text(out[0])
        self.assertIn("水彩 → 赛博朋克", text)
        self.assertIn("原图", text)
        self.assertIn("¥0.12", text)
        self.assertEqual(out[2]["value"], "▶ 按这个重出")
        self.assertEqual(out[4]["image"], str(self.source))
        self.assertEqual(out[4]["intent"]["style"], "赛博朋克")

    def test_style_change_after_color_keeps_last_style(self):
        # 调色那一轮的 intent 里没有风格，靠 state["style"] 续上「水彩」
        prev = self._prev()
        prev["style"] = "水彩"
        prev["intent"] = {
            "action": "tweak",
            "scenario": "color",
            "style": "",
            "mode": "轻量",
            "hards": [],
            "goal": "再暖一点",
        }
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(
                "换成赛博朋克", [], "风格化", True, str(self.source), prev
            )

        self.assertIn("水彩 → 赛博朋克", self._text(out[0]))
        self.assertEqual(out[4]["style"], "赛博朋克")

    def test_mode_tweak(self):
        # 99 号：档位取消 → 「彻底一点」不再接话改，转成功能提问，回一句「只有一套标准渲染」；
        # 挂着的计划与上下文原样保留
        prev = self._prev()
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("彻底一点", [], "风格化", True, str(self.source), prev)

        text = self._text(out[0])
        self.assertIn("标准渲染", text)
        self.assertEqual(out[4], prev)  # 挂着的计划/上下文原样不动
        self.assertEqual(out[4]["intent"]["style"], "水彩")

    def test_tweak_without_context_asks_for_image(self):
        # 98 号：没传图、没计划、没成品时说「再暖一点」→ 先要图，不再回「参数改好了」
        out = ui._on_chat("再暖一点", [], "风格化", True)

        self.assertIs(out[2]["visible"], False)  # chat_go 仍隐藏
        self.assertIs(out[3]["visible"], False)  # 微调按钮也不给
        text = self._text(out[0])
        self.assertIn("先给我一张图", text)
        self.assertNotIn("我打算这么干", text)
        self.assertNotIn("value", out[6])  # 场景控件不动

    def test_go_resets_button_and_suggests_next_steps(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            head = ui._on_chat("做一张水彩头像", [], "风格化", True, str(self.source))
            self.assertEqual(head[2]["value"], "▶ 就按这个做")
            past, go, tune, state = ui._on_go(head[0], head[4])

        self.assertEqual(go["value"], "▶ 就按这个做")
        self.assertIs(go["visible"], False)
        self.assertIs(tune["visible"], True)
        self.assertTrue(state.get("result"))
        last = str(past[-1].get("content") or "")
        self.assertIn("再暖一点", last)
        self.assertIn("换成赛博朋克", last)
        self.assertIn("换个创意", last)


class ChatDialogV98Test(unittest.TestCase):
    """98 号：真实模式对话验收暴露的问题回归（插问不丢计划 / 打字确认 / 改主意 / 敏感词 / 失败不当成品）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.source = (
            Path(__file__).resolve().parent.parent / "assets" / "samples" / "style_sample_corgi.jpg"
        )
        self.assertTrue(self.source.is_file())

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def _text(self, messages):
        return "\n".join(str(item.get("content") or "") for item in messages)

    def _pending(self, style="古典油画", mode="轻量"):
        return {
            "intent": {
                "action": "create",
                "scenario": "style",
                "style": style,
                "mode": mode,
                "hards": [],
                "goal": "把这张图做成油画感觉的",
            },
            "session": "prev",
            "image": str(self.source),
            "plan": "旧计划",
            "style": style,
            "mode": mode,
        }

    def test_ask_mid_plan_keeps_pending_plan(self):
        prev = self._pending()
        out = ui._on_chat("等等，彻底和轻量有什么区别？", [], "风格化", True, str(self.source), prev)

        self.assertIs(out[2]["visible"], True)  # 「▶ 就按这个做」还在
        self.assertIs(out[3]["visible"], False)
        self.assertEqual(out[4].get("session"), "prev")  # 挂着的计划没被插问清空
        self.assertIn("标准渲染", self._text(out[0]))  # 99 号：不再分档，统一解释标准渲染

    def test_ask_with_result_keeps_tune_button(self):
        prev = self._pending()
        prev["session"] = ""
        prev["result"] = str(self.source)
        out = ui._on_chat("彻底和轻量有什么区别？", [], "风格化", True, None, prev)

        self.assertIs(out[2]["visible"], False)
        self.assertIs(out[3]["visible"], True)  # 出过图的「去手动微调」还在

    def test_change_mind_without_result_plans_on_original(self):
        prev = self._pending(style="古典油画")
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("算了，改成水彩吧", [], "风格化", True, str(self.source), prev)

        text = self._text(out[0])
        self.assertIn("风格从 古典油画 → 水彩", text)
        self.assertIn("我打算这么干", text)
        self.assertIn("用你这张原图渲染", text)
        self.assertIs(out[2]["visible"], True)
        self.assertEqual(out[2]["value"], "▶ 就按这个做")  # 还没出过图，不叫「重出」
        self.assertEqual(out[4]["style"], "水彩")
        self.assertEqual(out[4]["result"], "")  # 没出过成品就别填 result
        self.assertEqual(out[4]["image"], str(self.source))

    def test_color_tweak_without_result_colors_original(self):
        prev = self._pending(style="水彩")
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("再暖一点", [], "风格化", True, str(self.source), prev)

        text = self._text(out[0])
        self.assertIn("色温 +15", text)
        self.assertIn("在你这张原图上调", text)
        self.assertEqual(out[2]["value"], "▶ 就按这个做")

    def test_confirm_intent_rules(self):
        self.assertTrue(ui._confirm_intent("就按这个做"))
        self.assertTrue(ui._confirm_intent("好的，开始吧"))
        self.assertTrue(ui._confirm_intent("确认。"))
        self.assertFalse(ui._confirm_intent("可以吗？"))
        self.assertFalse(ui._confirm_intent("彻底和轻量有什么区别"))
        self.assertFalse(ui._confirm_intent("就按这个做" * 4))  # 超过 12 字不算短句确认

    def test_confirm_without_plan_is_rejected(self):
        out = ui._on_chat("就按这个做", [], "风格化", True)

        self.assertIn("还没有待确认的计划", self._text(out[0]))
        self.assertIs(out[2]["visible"], False)

    def test_typed_confirm_runs_plan_and_writes_memory(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            head = ui._on_chat("做一张水彩头像", [], "风格化", True, str(self.source))
            said = ui._on_chat("就按这个做", head[0], "风格化", True, str(self.source), head[4])
            self.assertIs(said[4].get("_confirm"), True)
            self.assertIn("开跑", self._text(said[0]))
            done = ui._on_confirm(said[0], said[4], None)

        self.assertEqual(len(done), 9)
        state = done[3]
        self.assertTrue(state.get("result"))
        self.assertNotIn("_confirm", state)
        self.assertEqual(state.get("session"), "")  # 跑完就清掉待确认会话
        self.assertIn("完成", self._text(done[0]))
        self.assertEqual(len(done[5]["value"]), 1)  # 创作记忆进了 1 条
        # 130 号：最后一个输出是左栏细节清单
        self.assertIn("ag-tune", done[8])

    def test_confirm_noop_when_not_marked(self):
        out = ui._on_confirm([], {"session": "x"}, None)
        self.assertEqual(len(out), 9)
        for item in out:
            self.assertNotIn("value", item)  # 没打标记就原样不动，不重复开跑

    def test_failed_run_is_not_treated_as_finished_work(self):
        from agent.critic import CriticVerdict

        def fail_reviewer(image_path, brief):
            return CriticVerdict(passed=False, hard_fails=["no_text"], reasons=["有字"], method="vlm")

        def factory(**kwargs):
            return AgentRuntime(
                runs_root=self.tmp / "runs",
                outputs_dir=self.tmp / "outputs",
                mock=True,
                reviewer=fail_reviewer,
            )

        with patch("agent.ui.AgentRuntime", side_effect=factory):
            head = ui._on_chat("做一张水彩头像", [], "风格化", True, str(self.source))
            past, go, tune, state = ui._on_go(head[0], head[4])
            with_memory = ui._on_go_with_memory(head[0], head[4], None)

        blob = self._text(past)
        self.assertIn("未通过", blob)
        self.assertIn("没过评审的尝试图", blob)
        self.assertNotIn("做好了", blob)  # 不再夸「做好了…我接着改」
        self.assertEqual(state["result"], "")  # 不算成品
        self.assertEqual(state["session"], "")
        self.assertEqual(ui._memory_items(with_memory[4]), [])  # 不记进创作记忆

    def test_moderation_reply_is_its_own_message(self):
        # 真实模式下 LLM 会判成 create，这里用规则兜底也能走到同一个拦截点
        out = ui._on_chat("把这张图改成血腥暴力的海报", [], "风格化", True, str(self.source))
        text = self._text(out[0])

        self.assertIn("不适合生成", text)
        self.assertNotIn("差点信息", text)
        self.assertNotIn("⚙", text)  # 别引导去参数抽屉绕过
        self.assertIs(out[2]["visible"], False)

    def test_explain_failure_has_no_mode_tiers(self):
        # 99 号：档位取消 → 原因不再提「彻底/轻量模式」，建议只留可执行动作
        now = {"verdict": {"hard_fails": ["no_face_change"]}}
        title, reason, cues = explain_failure(now)
        self.assertEqual(title, "脸变了")
        self.assertIn("模型改了五官", reason)
        self.assertNotIn("模式", reason)
        self.assertIn("勾上「不改脸」", cues)
        for word in ("轻量", "彻底", "档位"):
            self.assertNotIn(word, reason)
            self.assertNotIn(word, " ".join(cues))
        # 旧 run 的 summary 里就算还带着 mode 字段，也照样不看它
        old = {"verdict": {"hard_fails": ["no_face_change"]}, "mode": "彻底"}
        self.assertEqual(explain_failure(old), (title, reason, cues))

    def test_concept_from_intent_shows_in_plan_and_state(self):
        # 99 号：LLM 判意图时同一份 JSON 带出创意概念 → 计划卡最前面先亮「创意」+ 画面，state 记住它
        def fake_parse(text, history=None, *, has_input=False, mock=False):
            return director.Intent(
                action="create",
                scenario="style",
                style="赛博朋克",
                goal="把这张图改成赛博朋克风格",
                concept={
                    "title": "机械打工犬",
                    "hook": "被裁的柴犬蹲在霓虹雨夜等一单外卖",
                    "visual": "便利店门口，胸口电量屏只剩 1%",
                },
            )

        with patch("agent.ui.director.parse_intent", side_effect=fake_parse), \
             patch("agent.ui.AgentRuntime", side_effect=self._factory), \
             patch("agent.ui.ideator.make_concept") as make:
            # 这句话不带「换成/改成」动词，不会被接话改拦走，走 create 分支
            out = ui._on_chat("帮我做一张赛博朋克风格的头像", [], "风格化", True, str(self.source))

        make.assert_not_called()  # 意图里已经带了创意，不再多花一次 LLM 调用
        text = self._text(out[0])
        # 126：方案卡改成 HTML 卡片，创意块用 ag-idea-title / ag-idea-hook / ag-idea-visual
        self.assertIn("ag-idea-title", text)
        self.assertIn("《机械打工犬》", text)
        self.assertIn("被裁的柴犬蹲在霓虹雨夜等一单外卖", text)
        self.assertIn("ag-idea-visual", text)
        self.assertIn("画面：便利店门口，胸口电量屏只剩 1%", text)
        self.assertLess(text.index("ag-idea-title"), text.index("ag-plan-sum"))
        self.assertEqual(out[4]["concept"]["title"], "机械打工犬")
        self.assertEqual(out[4]["concept"]["visual"], "便利店门口，胸口电量屏只剩 1%")
        self.assertEqual(out[4]["intent"]["concept"]["hook"], "被裁的柴犬蹲在霓虹雨夜等一单外卖")

    def test_missing_concept_filled_by_ideator(self):
        # 没带概念的路径（规则判意图）→ 创意总监补一个（走 ideator.make_concept），结果同样进计划卡
        idea = {
            "title": "雨夜等单的柴犬",
            "hook": "霓虹雨夜，电量只剩 1%",
            "visual": "便利店门口蹲着一只机械柴犬",
        }
        text = "做一张赛博朋克风格的头像"
        rule_intent = director.intent_from_rules(text, has_input=True)
        with patch("agent.ui.director.parse_intent", return_value=rule_intent), \
             patch("agent.ui.ideator.make_concept", return_value=idea) as make, \
             patch("agent.ui.ideator.review_concept", return_value=(5, [])), \
             patch("agent.ui.researcher.research", return_value={}), \
             patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(text, [], "风格化", False, str(self.source))

        make.assert_called_once()
        text_out = self._text(out[0])
        self.assertIn("ag-idea-title", text_out)
        self.assertIn("《雨夜等单的柴犬》", text_out)
        self.assertIn("ag-idea-visual", text_out)
        self.assertIn("画面：便利店门口蹲着一只机械柴犬", text_out)
        self.assertEqual(out[4]["concept"]["title"], "雨夜等单的柴犬")
        self.assertEqual(out[4]["intent"]["concept"]["title"], "雨夜等单的柴犬")

    def test_ideator_failure_does_not_block_plan(self):
        # 创意总监挂了/超时 → 静默跳过，计划照出，不阻断出图
        text = "做一张赛博朋克风格的头像"
        rule_intent = director.intent_from_rules(text, has_input=True)
        with patch("agent.ui.director.parse_intent", return_value=rule_intent), \
             patch("agent.ui.ideator.make_concept", side_effect=RuntimeError("网络超时")), \
             patch("agent.ui.researcher.research", return_value={}), \
             patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(text, [], "风格化", False, str(self.source))

        out_text = self._text(out[0])
        self.assertIn("我打算这么干", out_text)
        self.assertNotIn("**创意**", out_text)
        self.assertIs(out[2]["visible"], True)  # 计划照出，等确认
        self.assertEqual(out[4]["concept"], {})

    def test_tweak_concept_asks_ideator_for_new_idea(self):
        # 「换个创意」：风格不变，带上一版概念让创意总监重想一个
        prev = self._pending(style="赛博朋克")
        prev["hards"] = ["no_face_change"]
        prev["concept"] = {"title": "机械打工犬", "hook": "旧梗", "visual": "旧画面"}
        new_idea = {"title": "赛博加班猫", "hook": "凌晨三点还在改需求", "visual": "工位上趴着一只电路猫"}
        with patch("agent.ui.AgentRuntime", side_effect=self._factory), \
             patch("agent.ui.ideator.make_concept", return_value=new_idea) as make, \
             patch("agent.ui.ideator.review_concept", return_value=(5, [])), \
             patch("agent.ui.researcher.research", return_value={}):
            out = ui._on_chat("换个创意", [], "风格化", False, str(self.source), prev)

        make.assert_called_once()
        kwargs = make.call_args.kwargs
        self.assertEqual(kwargs.get("prev", {}).get("title"), "机械打工犬")
        self.assertEqual(kwargs.get("style"), "赛博朋克")
        text = self._text(out[0])
        self.assertIn("换个创意：《机械打工犬》→《赛博加班猫》", text)
        self.assertEqual(out[4]["concept"]["title"], "赛博加班猫")
        self.assertEqual(out[4]["style"], "赛博朋克")  # 风格不动
        self.assertEqual(out[4]["hards"], ["no_face_change"])  # 硬要求继承


class TestGuidedScripts(unittest.TestCase):
    """A5-1：三条体验脚本 —— 点 chip 自动带示例图 + 自动执行 + 写 1 条记忆。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.samples = Path(ui.__file__).resolve().parent.parent / "assets" / "samples"

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def _run(self, index):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            return ui._on_guided(index, [], ui.SCENE_STYLE, True, {}, [])

    def _texts(self, messages):
        return [ui._message_text(item.get("content")) for item in messages]

    def test_three_scripts_and_samples_exist(self):
        self.assertEqual(len(ui.GUIDED_SCRIPTS), 3)
        self.assertEqual(
            [item["text"] for item in ui.GUIDED_SCRIPTS],
            ["做一张水彩头像", "来张梗图", "把这张图调成电影感"],
        )
        for item in ui.GUIDED_SCRIPTS:
            self.assertTrue((self.samples / item["sample"]).is_file())
            self.assertIn("体验脚本", item["intro"])

    def test_guided_style_runs_end_to_end(self):
        out = self._run(0)

        # 99 号：去掉 mode_radio → 15 个输出；130 号追加细节清单 → 16
        self.assertEqual(len(out), 16)
        self.assertIn('ag-tune', out[15])
        self.assertTrue(str(out[0]["value"]).endswith("style_sample_portrait.jpg"))
        self.assertIs(out[0]["visible"], True)

        messages = out[2]
        texts = self._texts(messages)
        self.assertEqual(messages[0]["role"], "assistant")
        self.assertIn("体验脚本", texts[0])
        self.assertIn("做一张水彩头像", texts)
        self.assertTrue(any("我打算这么干" in text for text in texts))
        self.assertIn("成品", "\n".join(texts))
        # 跑完：确认按钮收起、微调出现、state 里留了成品
        self.assertIs(out[3]["visible"], False)
        self.assertIs(out[4]["visible"], True)
        self.assertTrue(out[5].get("result"))
        # 记忆 1 条 + 图墙 1 格 + 标题带条数（memory_store 11 / memory_list 12 / memory_title 14）
        self.assertEqual(len(out[11]), 1)
        self.assertEqual(out[11][0]["label"], "水彩 · 做一张水彩头像")
        self.assertEqual(len(out[12]["value"]), 1)
        self.assertEqual(out[14]["value"], "创作记忆 · 1")

    def test_guided_meme_and_film_scripts(self):
        meme = self._run(1)
        self.assertEqual(len(meme), 16)
        self.assertEqual(meme[11][0]["label"], "梗图 · 来张梗图")
        self.assertTrue(str(meme[0]["value"]).endswith("style_sample_corgi.jpg"))
        self.assertEqual(meme[14]["value"], "创作记忆 · 1")

        film = self._run(2)
        self.assertEqual(film[11][0]["label"], "电影感 · 把这张图调成电影感")
        self.assertTrue(str(film[0]["value"]).endswith("style_sample_lake.jpg"))

    def test_guided_missing_sample_no_crash(self):
        bad = (
            {"text": "做一张水彩头像", "sample": "nope.jpg", "intro": "🎬 体验脚本 · 测试"},
        )
        with patch.object(ui, "GUIDED_SCRIPTS", bad):
            with patch("agent.ui.AgentRuntime", side_effect=self._factory):
                out = ui._on_guided(0, [], "风格化", True, {}, [])

        self.assertEqual(len(out), 16)
        self.assertIn("示例图缺失", self._texts(out[2])[-1])
        # 记忆没有被改动（返回的是 update，不是新列表）
        self.assertNotIsInstance(out[11], list)

    def test_guided_index_out_of_range(self):
        out = self._run(99)

        self.assertEqual(len(out), 16)
        self.assertTrue(str(out[0]["value"]).endswith("style_sample_portrait.jpg"))


class ChatKbTest(unittest.TestCase):
    """A5-2：演练模式问功能 → 直接答知识库，不排计划。"""

    def test_chat_ask_mode_question_mock(self):
        # 99 号：不再分档 → 问「彻底和轻量差在哪」会被告知只有一套「标准渲染」
        out = ui._on_chat("彻底和轻量差在哪", [], "风格化", True)

        text = ui._message_text(out[0][-1].get("content"))
        self.assertIn("标准渲染", text)
        self.assertIn("不分档", text)
        self.assertIs(out[2]["visible"], False)
        self.assertEqual(out[4], {})


class RouteGateTest(unittest.TestCase):
    """101 号：读图画像 → 路线闸门 → 计划卡徽标 / swap 不硬做。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.source = (
            Path(ui.__file__).resolve().parent.parent
            / "assets"
            / "samples"
            / "style_sample_corgi.jpg"
        )
        self.subject = {
            "subject": "一只柯基，坐姿正面",
            "traits": ["短腿", "大耳朵"],
            "vibe": "日常正经",
            "meme_potential": "low",
            "aesthetic_potential": "high",
            "why": "主体太端正",
        }
        self.aesthetic = {
            "route": "aesthetic",
            "title": "窗边的柯基",
            "hook": "午后的光",
            "visual": "窗台、逆光、毛边发光",
            "meme_source": "none",
            "swap_hint": "",
        }

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def _brief(self, text="给这只柯基做个搞笑的梗图"):
        intent = director.intent_from_rules(text, has_input=True)
        # 豆包验收修正：123 后真实模式默认联网查梗，这里必须 mock=True 才保证单测离线
        return ui._brief_from_intent(intent, str(self.source), mock=True)

    def _text(self, messages):
        return "\n".join(ui._message_text(item.get("content")) for item in messages)

    def test_attach_concept_reads_subject_and_reviews(self):
        brief = self._brief()
        rewritten = dict(self.aesthetic, title="改后")
        with patch("agent.ui.scout.read_subject", return_value=self.subject) as read, \
             patch(
                 "agent.ui.ideator.make_concept",
                 side_effect=[self.aesthetic, rewritten],
             ) as make, \
             patch(
                 "agent.ui.ideator.review_concept",
                 side_effect=[(2, ["道具堆砌"]), (5, [])],
             ):
            out = ui._attach_concept(
                brief, "给这只柯基做个搞笑的梗图", mock=False
            )

        read.assert_called_once()
        kwargs = make.call_args_list[0].kwargs
        self.assertEqual(kwargs["subject"], self.subject)
        self.assertTrue(kwargs["wants_meme"])
        self.assertIn("hotspot", kwargs)
        self.assertEqual(make.call_count, 2)
        self.assertEqual(make.call_args_list[1].kwargs["issues"], ["道具堆砌"])
        self.assertEqual(out["title"], "改后")
        self.assertEqual(brief.extra["concept"]["title"], "改后")

    def test_attach_concept_mock_never_calls(self):
        brief = self._brief()
        with patch("agent.ui.scout.read_subject") as read, \
             patch("agent.ui.ideator.make_concept") as make, \
             patch("agent.ui.ideator.review_concept") as review:
            self.assertEqual(
                ui._attach_concept(brief, "给这只柯基做个梗图", mock=True), {}
            )
        read.assert_not_called()
        make.assert_not_called()
        review.assert_not_called()

    def test_swap_route_falls_back_to_aesthetic(self):
        swap = {
            "route": "swap",
            "title": "",
            "hook": "",
            "visual": "",
            "meme_source": "none",
            "swap_hint": "这张柯基太端正、没戏，硬做梗只会堆道具",
        }
        rule_intent = director.intent_from_rules("给这只柯基做张赛博梗图", has_input=True)
        with patch("agent.ui.director.parse_intent", return_value=rule_intent), \
             patch("agent.ui.scout.read_subject", return_value=self.subject), \
             patch(
                 "agent.ui.ideator.make_concept", side_effect=[swap, self.aesthetic]
             ), \
             patch("agent.ui.ideator.review_concept", return_value=(5, [])), \
             patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(
                "给这只柯基做张赛博梗图", [], "风格化", False, str(self.source)
            )

        text = self._text(out[0])
        self.assertIn("这张柯基太端正", text)
        self.assertIn("美感大片", text)
        # 126：路线徽标从 `**路线**：…` 改成卡片里的 ag-pill-route
        self.assertIn('ag-pill-route">美感大片', text)
        self.assertIs(out[2]["visible"], True)
        self.assertEqual(out[4]["concept"]["route"], "aesthetic")

    def test_format_plan_route_badges(self):
        base = {
            "summary": "风格化",
            "steps": [],
            "estimate": {"images": 1, "cost_cny": 0.0, "latency_s": (1, 2)},
            "budget": {"max_images": 1, "max_cost_cny": 0.5, "max_seconds": 60},
        }
        cases = (
            ("aesthetic", "", "**路线**：美感大片（不硬做梗）"),
            ("meme", "subject", "**路线**：反差梗 · 梗来自主体自身"),
            ("meme", "hotspot", "**路线**：反差梗 · 借用热梗"),
            ("swap", "", "**路线**：美感大片（不硬做梗）"),
        )
        for route, source, expect in cases:
            concept = dict(self.aesthetic, route=route, meme_source=source)
            text = ui.format_plan(dict(base, concept=concept))
            self.assertIn(expect, text)

    def test_format_plan_old_concept_starts_with_creativity(self):
        base = {
            "summary": "风格化",
            "steps": [],
            "estimate": {"images": 1, "cost_cny": 0.0, "latency_s": (1, 2)},
            "budget": {"max_images": 1, "max_cost_cny": 0.5, "max_seconds": 60},
            "concept": {"title": "雨夜", "hook": "等单", "visual": "门口"},
        }
        self.assertTrue(ui.format_plan(base).startswith("**创意**："))


class CaptionPosterTest(unittest.TestCase):
    """120 号：宣传图单张走 poster 大字 + 计划卡真人脸参考图提示。"""

    def test_brief_poster_for_promo(self):
        intent = director.Intent(
            action="create", scenario="create", goal="做一张韩立名震天南的宣传图", raw="做一张韩立名震天南的宣传图"
        )
        self.assertEqual(ui._brief_from_intent(intent, "", mock=True).caption_style, "poster")

    def test_brief_subtitle_for_ordinary_meme(self):
        intent = director.Intent(
            action="create", scenario="meme", goal="做一张猫猫梗图", raw="做一张猫猫梗图"
        )
        self.assertEqual(ui._brief_from_intent(intent, "", mock=True).caption_style, "subtitle")

    def test_plan_hint_only_with_lore(self):
        base = {
            "summary": "风格化",
            "steps": [],
            "estimate": {"images": 1, "cost_cny": 0.0, "latency_s": (1, 2)},
            "budget": {"max_images": 1, "max_cost_cny": 0.5, "max_seconds": 60},
        }
        with_lore = dict(base, lore={"title": "异人之下 · 诸葛青"})
        self.assertIn("自己上传那张脸的参考图", ui.format_plan(with_lore))
        self.assertNotIn("自己上传那张脸的参考图", ui.format_plan(base))


if __name__ == "__main__":
    unittest.main()
