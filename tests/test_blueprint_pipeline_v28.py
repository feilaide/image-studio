"""v28 蓝图后端统一管线 + 前端减法 测试。零真实网络。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from modules import blueprint
from modules.blueprint import BlueprintError

_VALID_BP = {
    "subject": {"name": "格温", "identity": "蓝紫色大波浪", "weight": "primary", "framing": "全身入镜"},
    "outfit": {
        "type": "蓝色恐龙皮套",
        "details": "拉链在背后",
        "anatomy_constraint": "全图一人两足直立，禁止额外四肢、禁止角色融合、禁止多余肢体",
    },
    "style": {"direction": "游戏原画叙事插画", "mood": "轻松搞笑", "avoid": ["写实照片"]},
    "props": [{"name": "战队旗", "position": "画面右上角", "must_keep": True}],
    "companions": [{"name": "小橘猫", "details": "圆滚滚", "position": "主角脚边", "scale": "明显小于主角"}],
    "scene": {"place": "训练室", "depth": "前中后景层次分明", "rule": "禁止空泛纯色背景"},
    "negative": ["多余肢体", "角色融合", "五官模糊"],
}


class TestBuildIntentText(unittest.TestCase):

    def test_full_fields(self):
        text = blueprint.build_intent_text(
            "格温", "训练室里", ["小橘猫", "战队旗"], "赛博风", "整体高饱和"
        )
        for frag in ("格温", "训练室里", "小橘猫", "战队旗", "赛博风", "整体高饱和"):
            self.assertIn(frag, text)

    def test_empty_all_no_raise(self):
        self.assertEqual(blueprint.build_intent_text("", "", [], "", ""), "")
        self.assertEqual(blueprint.build_intent_text(None, None, None, None, None), "")

    def test_partial_fields(self):
        text = blueprint.build_intent_text("格温", "", [], "", "")
        self.assertIn("格温", text)
        self.assertNotIn("场景", text)
        self.assertNotIn("画风", text)

    def test_blank_element_names_skipped(self):
        text = blueprint.build_intent_text("A", "", ["  ", "橘猫", ""], "", "")
        self.assertIn("橘猫", text)
        self.assertNotIn("、、", text)


class TestComposeFinalPrompt(unittest.TestCase):

    def _run(self, ark_return, draft=None):
        with mock.patch.object(blueprint, "draft_blueprint_from_text",
                               return_value=draft if draft is not None else dict(_VALID_BP)), \
             mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=ark_return):
            return blueprint.compose_final_prompt(
                "格温", "训练室里", ["小橘猫"], "赛博风", "高饱和"
            )

    def test_success_keeps_constraints(self):
        anatomy = _VALID_BP["outfit"]["anatomy_constraint"]
        polished = f"画面中央是格温，{anatomy}。禁止出现：多余肢体、角色融合、五官模糊。画风统一为赛博风。"
        result = self._run(polished)
        self.assertTrue(result.startswith("画面中央是格温"))
        self.assertIn(anatomy, result)
        for n in ("多余肢体", "角色融合", "五官模糊"):
            self.assertIn(n, result)

    def test_polish_none_returns_skeleton(self):
        result = self._run(None)
        self.assertIn("【主体】", result)          # 骨架分段标记
        self.assertIn(_VALID_BP["outfit"]["anatomy_constraint"], result)
        self.assertIn("多余肢体", result)

    def test_polish_lost_constraint_returns_skeleton(self):
        result = self._run("一段没有硬约束的润色结果。")
        self.assertIn("【主体】", result)
        self.assertIn(_VALID_BP["outfit"]["anatomy_constraint"], result)

    def test_draft_error_propagates(self):
        with mock.patch.object(blueprint, "draft_blueprint_from_text",
                               side_effect=BlueprintError("draft 挂了")):
            with self.assertRaises(BlueprintError):
                blueprint.compose_final_prompt("格温", "训练室", [], "赛博风", "")

    def test_empty_intent_raises(self):
        with self.assertRaises(BlueprintError):
            blueprint.compose_final_prompt("", "", [], "", "")

    def test_ref_hints_passed_into_prompt(self):
        result = self._run(None)
        # 未传 hint 时不应出现参考图声明
        self.assertNotIn("参考图用途", result)


class TestFrontendRemoved(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import gradio as gr
        gr.Blocks.launch = lambda *a, **k: None
        import app as app_module
        cls.app = app_module

    def test_blueprint_widgets_gone(self):
        gone = ["bp_natural", "bp_draft_btn", "blueprint_json", "blueprint_validate_btn",
                "blueprint_gen_btn", "blueprint_status", "blueprint_review_btn",
                "blueprint_review_box"]
        self.assertEqual([n for n in gone if hasattr(self.app, n)], [])

    def test_blueprint_handlers_gone(self):
        gone = ["_do_blueprint_draft", "_do_blueprint_validate",
                "_do_blueprint_gen_prompt", "_do_blueprint_review"]
        self.assertEqual([n for n in gone if hasattr(self.app, n)], [])

    def test_prompt_box_kept_and_hidden_area(self):
        self.assertTrue(hasattr(self.app, "meme_prompt_full"))
        self.assertIn("高级·查看/编辑提示词", (ROOT / "app.py").read_text(encoding="utf-8"))

    def test_pipeline_wired(self):
        import inspect
        src = inspect.getsource(self.app._do_total_prompt_gen)
        self.assertIn("compose_final_prompt", src)

    def test_no_blueprint_accordion_text(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("蓝图模式", src)
        self.assertNotIn("blueprint_json", src)

    def test_backend_functions_kept(self):
        for n in ("draft_blueprint_from_text", "build_blueprint_prompt",
                  "validate_blueprint", "review_generated_image",
                  "build_intent_text", "compose_final_prompt"):
            self.assertTrue(hasattr(blueprint, n), n)


if __name__ == "__main__":
    unittest.main(verbosity=2)
