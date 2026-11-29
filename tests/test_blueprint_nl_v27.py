"""v27 蓝图自然语言化 + 自定义风格收进下拉 + 死代码清理 测试。零真实网络。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

from modules import blueprint


def _patch_ark():
    p = mock.patch.object(blueprint, "ark_chat")
    m = p.start()

    def _extract(s):
        if not isinstance(s, str):
            return s
        try:
            return json.loads(s)
        except Exception:
            return None

    m.extract_json.side_effect = _extract
    return p, m


_VALID_BP = {
    "subject": {"name": "格温", "identity": "蓝紫色大波浪", "weight": "primary", "framing": "全身入镜"},
    "outfit": {
        "type": "蓝色恐龙皮套",
        "source_character": "格温",
        "details": "拉链在背后",
        "anatomy_constraint": "全图一人两足直立，禁止额外四肢、禁止角色融合、禁止多余肢体",
    },
    "style": {"direction": "游戏原画叙事插画", "mood": "轻松搞笑", "avoid": ["写实照片"]},
    "props": [{"name": "战队旗", "position": "画面右上角", "must_keep": True}],
    "companions": [{"name": "小橘猫", "details": "圆滚滚", "position": "主角脚边", "scale": "明显小于主角"}],
    "scene": {"place": "训练室", "depth": "前景桌面、中景主角、后景海报墙", "rule": "不要空泛纯色背景"},
    "negative": ["多余肢体", "角色融合"],
}


class TestDraftBlueprintFromText(unittest.TestCase):

    def setUp(self):
        self.p, self.mock_ark = _patch_ark()

    def tearDown(self):
        self.p.stop()

    def test_success(self):
        self.mock_ark.call_ark_chat.return_value = json.dumps(_VALID_BP, ensure_ascii=False)
        bp = blueprint.draft_blueprint_from_text("格温穿恐龙皮套在训练室")
        self.assertEqual(bp["subject"]["name"], "格温")
        self.assertEqual(bp["subject"]["identity"], "蓝紫色大波浪")
        self.assertIn("禁止额外四肢", bp["outfit"]["anatomy_constraint"])
        self.assertEqual(len(bp["props"]), 1)
        self.assertEqual(bp["props"][0]["position"], "画面右上角")
        self.assertEqual(bp["scene"]["place"], "训练室")
        self.assertEqual(bp["negative"], ["多余肢体", "角色融合"])
        # 纯文本调用，不带图片
        kwargs = self.mock_ark.call_ark_chat.call_args.kwargs
        self.assertNotIn("extra_user_content", kwargs)

    def test_success_fills_array_defaults(self):
        minimal = {
            "subject": {"name": "A", "identity": "红帽子", "weight": "primary", "framing": "全身入镜"},
            "outfit": {"type": "外套", "anatomy_constraint": "全图一人两足直立"},
            "style": {"direction": "像素风"},
        }
        self.mock_ark.call_ark_chat.return_value = json.dumps(minimal, ensure_ascii=False)
        bp = blueprint.draft_blueprint_from_text("一个红帽子角色")
        self.assertEqual(bp["props"], [])
        self.assertEqual(bp["companions"], [])
        self.assertEqual(bp["style"]["avoid"], [])
        self.assertTrue(bp["negative"])  # 未给则自动补常见崩坏项

    def test_empty_input_raises(self):
        for bad in ("", "   "):
            with self.assertRaises(blueprint.BlueprintError):
                blueprint.draft_blueprint_from_text(bad)
        self.mock_ark.call_ark_chat.assert_not_called()

    def test_ark_none_raises(self):
        self.mock_ark.call_ark_chat.return_value = None
        with self.assertRaises(blueprint.BlueprintError):
            blueprint.draft_blueprint_from_text("随便")

    def test_bad_json_raises(self):
        self.mock_ark.call_ark_chat.return_value = "不是 JSON"
        with self.assertRaises(blueprint.BlueprintError):
            blueprint.draft_blueprint_from_text("随便")

    def test_json_list_raises(self):
        self.mock_ark.call_ark_chat.return_value = "[1, 2, 3]"
        with self.assertRaises(blueprint.BlueprintError):
            blueprint.draft_blueprint_from_text("随便")

    def test_partial_defaults_filled(self):
        """AI 漏填必填字段时自动补默认，不因校验失败把用户卡住。"""
        broken = {"subject": {"name": "格温"}, "outfit": {}, "style": {}}
        self.mock_ark.call_ark_chat.return_value = json.dumps(broken, ensure_ascii=False)
        bp = blueprint.draft_blueprint_from_text("格温在海边")
        self.assertEqual(bp["subject"]["identity"], "保留角色标志性发型、配色与标志物")
        self.assertEqual(bp["subject"]["weight"], "primary")
        self.assertEqual(bp["subject"]["framing"], "全身入镜")
        self.assertEqual(bp["outfit"]["type"], "日常服装")
        self.assertIn("禁止额外四肢", bp["outfit"]["anatomy_constraint"])
        self.assertEqual(bp["style"]["direction"], "游戏原画叙事插画")
        self.assertTrue(bp["scene"]["place"])
        self.assertTrue(bp["scene"]["depth"])
        self.assertTrue(bp["negative"])

    def test_prop_missing_name_raises(self):
        bad = dict(_VALID_BP)
        bad["props"] = [{"position": "画面右上角"}]
        self.mock_ark.call_ark_chat.return_value = json.dumps(bad, ensure_ascii=False)
        with self.assertRaises(blueprint.BlueprintError):
            blueprint.draft_blueprint_from_text("随便")


class TestCustomStyleDropdown(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import gradio as gr
        gr.Blocks.launch = lambda *a, **k: None
        import app as app_module
        cls.app = app_module

    def test_option_constant(self):
        self.assertIn("自定义", self.app.CUSTOM_STYLE_OPTION)

    def test_show_when_custom_selected(self):
        upd, state = self.app._do_custom_style_visible(self.app.CUSTOM_STYLE_OPTION)
        self.assertTrue(upd.get("visible"))
        self.assertEqual(state, "")

    def test_hide_and_clear_when_fixed_style(self):
        upd, state = self.app._do_custom_style_visible("日系动漫风")
        self.assertFalse(upd.get("visible"))
        self.assertEqual(state, "")

    def test_apply_success_writes_state(self):
        fake = {"description": "冷调赛博", "features": {}, "style_prompt": "冷蓝紫霓虹赛博风，金属质感，高对比"}
        with mock.patch.object(self.app.style_lab, "expand_style_from_text", return_value=fake), \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            state, status = self.app._do_custom_style_apply("冷冷的高级赛博风")
        self.assertEqual(state, fake["style_prompt"])
        self.assertIn("✅", status)

    def test_apply_empty_warns(self):
        state, status = self.app._do_custom_style_apply("   ")
        self.assertEqual(state, "")
        self.assertIn("⚠️", status)

    def test_apply_failure_no_raise(self):
        with mock.patch.object(self.app.style_lab, "expand_style_from_text",
                               side_effect=self.app.style_lab.StyleLabError("AI 挂了")), \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            state, status = self.app._do_custom_style_apply("赛博风")
        self.assertEqual(state, "")
        self.assertIn("❌", status)


class TestDeadCodeRemoved(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import gradio as gr
        gr.Blocks.launch = lambda *a, **k: None
        import app as app_module
        cls.app = app_module

    def test_dead_functions_gone(self):
        dead = [
            "_scheme_join_workspace", "_refresh_scheme_dropdown", "_do_refresh_hotspots",
            "_auto_refresh_tick", "_deepen_selected", "_research_selected",
            "_save_research_to_elements", "_format_scheme_detail", "_format_brief_text",
            "_get_scheme", "_on_scheme_select", "_on_scheme_load", "_on_scheme_generate",
            "_scheme_display_text", "_flatten_elements_for_design",
        ]
        left = [n for n in dead if hasattr(self.app, n)]
        self.assertEqual(left, [])

    def test_kept_functions_alive(self):
        for n in ("_silent_fetch", "save_meme", "generate_meme", "_collect_selected_elem_imgs",
                  "_assemble_total_prompt", "_do_custom_style_visible", "_do_custom_style_apply"):
            self.assertTrue(hasattr(self.app, n), n)

    def test_blueprint_nl_widgets_gone_after_v28(self):
        """v28 起蓝图 UI 已下沉后端，前端入口应全部移除。"""
        for n in ("bp_natural", "bp_draft_btn", "blueprint_json", "blueprint_status"):
            self.assertFalse(hasattr(self.app, n), n)

    def test_old_expand_widgets_gone(self):
        old = ["expand_brief", "expand_hint", "expand_btn", "expanded_prompt", "expanded_features",
               "expand_save_name", "expand_save_btn", "expanded_desc_state"]
        left = [n for n in old if hasattr(self.app, n)]
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
