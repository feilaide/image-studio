"""v23 大成图蓝图测试：零真实 API，unittest 可直接 python 运行。"""
from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

import PIL.Image as Image


def _mkimg(w=64, h=64, color="blue"):
    cmap = {"r": "red", "g": "green", "b": "blue", "w": "white",
            "c": "cyan", "cy": "cyan", "o": "orange", "m": "magenta"}
    if color in cmap:
        color = cmap[color]
    return Image.new("RGB", (w, h), color)


_GOOD_BLUEPRINT = {
    "subject": {
        "name": "格温",
        "identity": "蓝紫色大波浪卷发、闪亮大眼睛、灵动气质",
        "weight": "primary",
        "framing": "全身入镜，脸和上半身是画面绝对焦点",
    },
    "outfit": {
        "type": "穿在身上的连体毛绒皮套",
        "source_character": "鳄鱼雷克顿",
        "details": "绿色鳄鱼鳞片质感、背脊背鳍",
        "anatomy_constraint": "全图只有一个完整角色：人形、两条腿直立；禁止额外长出动物四肢；尾巴是唯一附加物",
    },
    "props": [
        {"name": "巨型剪刀", "position": "右手握持", "must_keep": True},
    ],
    "companions": [
        {"name": "大飞鼠玩偶", "details": "灰色松鼠、黑贝雷帽", "position": "左手抱胸前", "scale": "小于主角"},
    ],
    "scene": {
        "place": "电竞夺冠舞台",
        "depth": "前景反光、中景主角、背景虚化奖杯",
        "rule": "场景服务主体、有叙事信息",
    },
    "style": {
        "direction": "游戏原画叙事插画",
        "mood": "精致、有氛围光影",
        "avoid": ["廉价毛绒玩具感", "塑料感"],
    },
    "negative": ["多余的腿/手臂/头", "格温五官被遮挡"],
}


def _patch_ark_chat(target="modules.blueprint.ark_chat"):
    p = mock.patch(target)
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


# ============================================================
# TestValidate
# ============================================================

class TestValidate(unittest.TestCase):

    def test_ok(self):
        from modules.blueprint import validate_blueprint
        bp = validate_blueprint(_GOOD_BLUEPRINT)
        self.assertEqual(bp["subject"]["name"], "格温")
        self.assertIsInstance(bp["props"], list)
        self.assertIsInstance(bp["negative"], list)

    def test_subject_identity_missing_raises(self):
        from modules.blueprint import validate_blueprint, BlueprintError
        bp = json.loads(json.dumps(_GOOD_BLUEPRINT))
        bp["subject"]["identity"] = ""
        with self.assertRaises(BlueprintError) as ctx:
            validate_blueprint(bp)
        self.assertIn("subject.identity", str(ctx.exception))

    def test_anatomy_constraint_missing_raises(self):
        from modules.blueprint import validate_blueprint, BlueprintError
        bp = json.loads(json.dumps(_GOOD_BLUEPRINT))
        del bp["outfit"]["anatomy_constraint"]
        with self.assertRaises(BlueprintError):
            validate_blueprint(bp)

    def test_style_direction_missing_raises(self):
        from modules.blueprint import validate_blueprint, BlueprintError
        bp = json.loads(json.dumps(_GOOD_BLUEPRINT))
        bp["style"]["direction"] = "   "
        with self.assertRaises(BlueprintError):
            validate_blueprint(bp)

    def test_array_fields_default(self):
        """props/companions/negative 缺失时自动补空列表，不报错。"""
        from modules.blueprint import validate_blueprint
        bp = json.loads(json.dumps(_GOOD_BLUEPRINT))
        del bp["props"]; del bp["companions"]; del bp["negative"]
        result = validate_blueprint(bp)
        self.assertEqual(result["props"], [])
        self.assertEqual(result["companions"], [])
        self.assertEqual(result["negative"], [])

    def test_style_avoid_list_default(self):
        from modules.blueprint import validate_blueprint
        bp = json.loads(json.dumps(_GOOD_BLUEPRINT))
        bp["style"]["avoid"] = "not a list"
        result = validate_blueprint(bp)
        self.assertEqual(result["style"]["avoid"], [])

    def test_not_dict_raises(self):
        from modules.blueprint import validate_blueprint, BlueprintError
        with self.assertRaises(BlueprintError):
            validate_blueprint(["array", "not", "dict"])


# ============================================================
# TestBuildPrompt
# ============================================================

class TestBuildPrompt(unittest.TestCase):

    def setUp(self):
        self.p_ark, self.mock_ark = _patch_ark_chat()

    def tearDown(self):
        self.p_ark.stop()

    def test_contains_anatomy_constraint_literal(self):
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(_GOOD_BLUEPRINT)
        # anatomy_constraint 的原文（从 _GOOD_BLUEPRINT 拷贝的硬约束文本）
        self.assertIn("人形、两条腿直立", p)
        self.assertIn("【硬约束 - 解剖结构", p)
        self.assertIn("禁止额外长出动物四肢", p)

    def test_contains_prop_positions(self):
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(_GOOD_BLUEPRINT)
        self.assertIn("巨型剪刀", p)
        self.assertIn("右手握持", p)
        self.assertIn("必须完整保留", p)

    def test_contains_companions_positions(self):
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(_GOOD_BLUEPRINT)
        self.assertIn("大飞鼠玩偶", p)
        self.assertIn("左手抱胸前", p)
        self.assertIn("小于主角", p)

    def test_contains_negative(self):
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(_GOOD_BLUEPRINT)
        self.assertIn("负面约束", p)
        self.assertIn("多余的腿/手臂/头", p)

    def test_no_old_clothing_phrasing(self):
        """关键：蓝图 prompt 里绝不能出现旧措辞。"""
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(_GOOD_BLUEPRINT)
        bad = ["衣着与参考图一致", "参考图一致", "保持主角"]
        for b in bad:
            self.assertNotIn(b, p, f"prompt 中不应包含旧措辞：{b}")
        # 新措辞必须有
        self.assertIn("服装", p)
        self.assertIn("蓝图为准", p)

    def test_subject_identity_and_framing(self):
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(_GOOD_BLUEPRINT)
        self.assertIn("蓝紫色大波浪卷发", p)
        self.assertIn("画面绝对焦点", p)

    def test_ref_hints_appended(self):
        from modules.blueprint import build_blueprint_prompt
        p = build_blueprint_prompt(
            _GOOD_BLUEPRINT,
            role_ref_hint="主角格温图：用于锁定身份",
            extra_ref_hints=[
                "鳄鱼图：仅用于皮套材质配色，禁止照搬四足身体结构与四肢数量",
                "大飞鼠图：仅用于玩偶外观",
            ],
        )
        self.assertIn("锁定身份", p)
        self.assertIn("禁止照搬四足身体结构", p)
        self.assertIn("仅用于玩偶外观", p)

    def test_no_scene_still_ok(self):
        """scene 全缺 → prompt 里显式提示禁止空背景。"""
        from modules.blueprint import build_blueprint_prompt
        bp = json.loads(json.dumps(_GOOD_BLUEPRINT))
        bp.pop("scene", None)
        p = build_blueprint_prompt(bp)
        self.assertIn("禁止空泛纯色背景", p)


# ============================================================
# TestReviewGeneratedImage
# ============================================================

class TestReviewGeneratedImage(unittest.TestCase):

    def setUp(self):
        self.p_ark, self.mock_ark = _patch_ark_chat()

    def tearDown(self):
        self.p_ark.stop()

    def test_review_pass_ok(self):
        from modules.blueprint import review_generated_image
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "pass": True,
            "checks": [
                {"item": "解剖结构正确", "ok": True, "note": ""},
                {"item": "道具剪刀位置正确", "ok": True, "note": ""},
            ],
            "problems": [],
        })
        r = review_generated_image(_mkimg(), _GOOD_BLUEPRINT)
        self.assertTrue(r["pass"])
        self.assertEqual(len(r["checks"]), 2)
        self.assertEqual(r["problems"], [])
        # 多模态调用参数检查
        call_kw = self.mock_ark.call_ark_chat.call_args.kwargs
        self.assertIn("extra_user_content", call_kw)

    def test_review_fail_when_any_check_false(self):
        """AI 标 pass=true 但 checks 里有 ok=false → 强制 pass=false。"""
        from modules.blueprint import review_generated_image
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "pass": True,
            "checks": [
                {"item": "解剖结构正确", "ok": True},
                {"item": "玩偶位置正确", "ok": False, "note": "趴在背上"},
            ],
            "problems": [],
        })
        r = review_generated_image(_mkimg(), _GOOD_BLUEPRINT)
        self.assertFalse(r["pass"])  # 强制 false

    def test_review_bad_json_degrade(self):
        from modules.blueprint import review_generated_image
        self.mock_ark.call_ark_chat.return_value = "not json"
        r = review_generated_image(_mkimg(), _GOOD_BLUEPRINT)
        self.assertFalse(r["pass"])
        self.assertIn("回看解析失败", r["problems"][0])

    def test_review_ark_returns_none_degrade(self):
        from modules.blueprint import review_generated_image
        self.mock_ark.call_ark_chat.return_value = None
        r = review_generated_image(_mkimg(), _GOOD_BLUEPRINT)
        self.assertFalse(r["pass"])
        self.assertIn("回看未执行", r["problems"][0])

    def test_review_none_image(self):
        from modules.blueprint import review_generated_image
        r = review_generated_image(None, _GOOD_BLUEPRINT)
        self.assertFalse(r["pass"])
        self.assertIn("成图为空", r["problems"][0])

    def test_review_bad_blueprint(self):
        from modules.blueprint import review_generated_image
        r = review_generated_image(_mkimg(), {"subject": {}})
        self.assertFalse(r["pass"])
        self.assertIn("蓝图校验失败", r["problems"][0])


# ============================================================
# TestOldApiCompat
# ============================================================

class TestOldApiCompat(unittest.TestCase):

    def test_build_meme_prompt_still_importable(self):
        from modules.meme_single import build_meme_prompt, generate_single
        # 签名检查
        p = build_meme_prompt(role="格温", scene="舞台", style="日漫")
        self.assertIsInstance(p, str)
        # generate_single 只检查可调用 + 签名
        import inspect
        sig = inspect.signature(generate_single)
        self.assertIn("role_img", sig.parameters)
        self.assertIn("prompt", sig.parameters)

    def test_meme_error_exists(self):
        from modules.meme import MemeError, _pil_to_data_url
        self.assertTrue(issubclass(MemeError, Exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
