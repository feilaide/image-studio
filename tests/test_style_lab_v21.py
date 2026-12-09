"""v21 风格继承谱系 + 参考图通路修复 + rebuild 实现 — 全量 mock 测试。

用 unittest + unittest.mock，可直接运行：
    python tests/test_style_lab_v21.py

每个 TestCase.setUp 独立临时目录 + patch module constants，
全程 mock ark_chat.call_ark_chat，零真实网络请求。
"""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# 让顶层运行时能 import modules/
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import modules.style_lab as sl
from modules.style_lab import StyleLabError
from PIL import Image


# ============================================================
# 共享辅助
# ============================================================

LEGACY = PROJECT_ROOT / "presets" / "styles.json"
assert LEGACY.exists(), f"legacy styles.json 不存在：{LEGACY}"

AI_GOOD_CHILD = json.dumps({
    "description": "赛博霓虹日系动漫子风格",
    "variation_features": {
        "color": ["霓虹紫红", "金属蓝"],
        "lighting": ["冷光霓虹"],
        "line_brush": ["锐利电子线条"],
    },
    "style_prompt": (
        "霓虹紫红与金属蓝主色，冷光霓虹照射，电子锐利线条，金属玻璃材质，"
        "高细节体积光渲染，中心主体构图，紧张而梦幻的赛博朋克日系融合氛围，"
        "保留日系动漫的角色脸型与服装辨识度，同时呈现未来都市质感。"
    ),
})

AI_GOOD_EXTRACT = json.dumps({
    "description": "霓虹风",
    "features": {"color": ["紫蓝", "霓虹"], "lighting": ["冷光"]},
    "style_prompt": "紫蓝霓虹色调，未来感材质，赛博朋克氛围。",
})


def _mkimg(c="red", size=(64, 64)):
    # PIL Image.new 颜色必须是完整名或 tuple，单字母缩写会报 unknown color specifier
    CM = {
        "r": "red", "g": "lime", "b": "blue", "w": "white",
        "cy": "cyan", "o": "orange", "m": "magenta",
        "red": "red", "green": "lime", "blue": "blue", "white": "white",
        "cyan": "cyan", "orange": "orange", "magenta": "magenta",
    }
    return Image.new("RGB", size, CM.get(c, c))


class _IsolatedTest(unittest.TestCase):
    """每个测试 setUp 独立临时目录 + patch module constants。"""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp())
        self._lib = self._tmp / "style_library"
        self._builtin = self._lib / "_builtin"
        self._custom = self._lib / "_custom"

        self._lib_patch = patch.object(sl, "LIB_DIR", self._lib)
        self._builtin_patch = patch.object(sl, "BUILTIN_DIR", self._builtin)
        self._custom_patch = patch.object(sl, "CUSTOM_DIR", self._custom)
        self._legacy_patch = patch.object(sl, "LEGACY_STYLES_PATH", LEGACY)

        self._lib_patch.start()
        self._builtin_patch.start()
        self._custom_patch.start()
        self._legacy_patch.start()

        sl.ensure_dirs()
        sl.migrate_builtin_styles()

    def tearDown(self):
        import shutil
        self._legacy_patch.stop()
        self._custom_patch.stop()
        self._builtin_patch.stop()
        self._lib_patch.stop()
        shutil.rmtree(self._tmp, ignore_errors=True)


# ============================================================
# 1. 旧档案兼容补全
# ============================================================

class TestV20Compat(_IsolatedTest):
    def test_get_style_auto_pads_missing_fields(self):
        """手动造一个缺 variation_features / lineage / parent 的 v20 风格 → get_style 自动补全。"""
        import json as _json
        sl.create_style_manual("v20老档", "d", "足够长的老提示词。")
        # 手动删掉新字段
        prof_path = self._custom / "v20老档" / "profile.json"
        p = _json.loads(prof_path.read_text(encoding="utf-8"))
        p.pop("variation_features", None)
        p.pop("lineage", None)
        p.pop("parent", None)
        prof_path.write_text(_json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
        # get_style 要补全
        got = sl.get_style("v20老档")
        assert got.get("parent") is None
        assert "variation_features" in got and len(got["variation_features"]) == 7
        assert "lineage" in got and got["lineage"] == ["v20老档"]


# ============================================================
# 2. extend_child_style
# ============================================================

class TestExtendChild(_IsolatedTest):
    def test_success_profile_correct(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            p, fb = sl.extend_child_style(
                parent_name="日系动漫", child_name="日系动漫·赛博霓虹",
                variation_desc="霓虹紫红主色 + 金属材质",
                pil_images=[_mkimg("cyan")],
                user_hint="更未来感",
            )
        assert fb is False
        assert p["parent"] == "日系动漫"
        assert p["type"] == "custom"
        assert p["source"] == "child_extend"
        assert p["lineage"] == ["日系动漫", "日系动漫·赛博霓虹"]
        assert len(p["variation_features"]) == 7
        assert any("霓虹" in v for v in p["variation_features"].get("color", []))
        assert "日系动漫" in p["style_prompt"] or "霓虹" in p["style_prompt"]
        assert p["reference_filenames"] == ["refs/001.jpg"]
        assert (self._custom / "日系动漫·赛博霓虹" / "refs" / "001.jpg").exists()

    def test_ai_failure_rules_fallback(self):
        """AI 返回 None → 规则兜底，正常落盘，fallback=True。"""
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=None):
            p, fb = sl.extend_child_style(
                parent_name="日系动漫", child_name="日系动漫·极简",
                variation_desc="极简线条、单色背景",
            )
        assert fb is True
        assert p["parent"] == "日系动漫"
        assert p["lineage"] == ["日系动漫", "日系动漫·极简"]
        # 兜底 prompt 是 父prompt + "；在此基础上，" + variation_desc
        parent_prompt = sl.get_style_prompt("日系动漫")
        assert parent_prompt in p["style_prompt"]
        assert "极简" in p["style_prompt"]
        # 差异原话进入 variation_features.mood
        assert any("极简" in (v or "") for v in p["variation_features"].get("mood", []))

    def test_ai_bad_json_rules_fallback(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value="not json {{{"):
            p, fb = sl.extend_child_style(
                parent_name="日系动漫", child_name="日系动漫·坏JSON",
                variation_desc="测试坏 JSON 兜底",
            )
        assert fb is True
        assert p["parent"] == "日系动漫"

    def test_param_errors_all_raise_stylelaberror(self):
        # 父不存在
        with self.assertRaises(StyleLabError):
            sl.extend_child_style("不存在", "x", "d")
        # 父子同名
        with self.assertRaises(StyleLabError):
            sl.extend_child_style("日系动漫", "日系动漫", "d")
        # 子重名
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "日系动漫·赛博霓虹", "d")
        with self.assertRaises(StyleLabError):
            sl.extend_child_style("日系动漫", "日系动漫·赛博霓虹", "d")

    def test_cyclic_inheritance_rejected(self):
        # P → B（用内置作 P）
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子B", "d")
        # 循环：让 日系动漫 的父 指向 子B → 应被 _validate_parent 拒绝
        # 直接测 _validate_parent
        with self.assertRaises(StyleLabError) as cm:
            sl._validate_parent("子B", "日系动漫")
        msg = str(cm.exception)
        assert "循环" in msg or "lineage" in msg or "禁止" in msg

    def test_empty_child_name_or_desc_rejected(self):
        with self.assertRaises(StyleLabError):
            sl.extend_child_style("日系动漫", "", "d")
        with self.assertRaises(StyleLabError):
            sl.extend_child_style("日系动漫", "子", "")


# ============================================================
# 3. build_render_prompt 零 API
# ============================================================

class TestBuildRenderPrompt(_IsolatedTest):
    def test_child_direct_snapshot_no_api(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子", "d")
        child = sl.get_style("子")
        expected = child["style_prompt"]
        with patch.object(sl.ark_chat, "call_ark_chat") as mock_call:
            result = sl.build_render_prompt("子", extra="加烟雾效果")
            # 关键断言：call_ark_chat 没被调
            self.assertEqual(mock_call.call_count, 0, "build_render_prompt 不应调 AI")
        assert expected in result
        assert "加烟雾效果" in result

    def test_extra_empty_no_concat(self):
        sl.create_style_manual("纯文字", "d", "一段足够长的提示词测试。")
        r1 = sl.build_render_prompt("纯文字")
        r2 = sl.build_render_prompt("纯文字", extra="")
        assert r1 == r2 == "一段足够长的提示词测试。"


# ============================================================
# 4. rebuild_child_prompt
# ============================================================

class TestRebuildChildPrompt(_IsolatedTest):
    def test_success_returns_true_and_updates(self):
        # 先造一个子风格
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子", "d")
        before = sl.get_style("子")
        old_version = before["version"]
        old_prompt = before["style_prompt"]

        # mock rebuild 的 AI 返回不同 prompt
        new_json = json.loads(AI_GOOD_CHILD)
        new_json["style_prompt"] = old_prompt + "【重建追加】"
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=json.dumps(new_json)):
            ok = sl.rebuild_child_prompt("子")
        assert ok is True
        after = sl.get_style("子")
        assert after["version"] == old_version + 1
        assert "【重建追加】" in after["style_prompt"]

    def test_ai_failure_returns_false_archive_unchanged(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子2", "d")
        before = sl.get_style("子2")
        old_prompt = before["style_prompt"]
        old_version = before["version"]
        # AI 返回 None
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=None):
            ok = sl.rebuild_child_prompt("子2")
        assert ok is False
        after = sl.get_style("子2")
        assert after["style_prompt"] == old_prompt
        assert after["version"] == old_version
        # AI 返回坏 JSON 也一样
        with patch.object(sl.ark_chat, "call_ark_chat", return_value="{{{bad"):
            ok2 = sl.rebuild_child_prompt("子2")
        assert ok2 is False
        # AI 返回缺 style_prompt 也一样
        with patch.object(sl.ark_chat, "call_ark_chat",
                          return_value=json.dumps({"description": "x", "variation_features": {}})):
            ok3 = sl.rebuild_child_prompt("子2")
        assert ok3 is False

    def test_top_level_returns_false(self):
        # 顶级风格 parent=None → 直接返回 False
        sl.create_style_manual("顶级", "d", "提示词足够长。")
        ok = sl.rebuild_child_prompt("顶级")
        assert ok is False

    def test_missing_returns_false(self):
        ok = sl.rebuild_child_prompt("不存在的风格")
        assert ok is False

    def test_child_parent_missing_returns_false(self):
        # 造个子风格，然后手动删掉父风格目录
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子3", "d")
        # 手动把 profile 里 parent 指到不存在的
        import json as _j
        prof_path = self._custom / "子3" / "profile.json"
        p = _j.loads(prof_path.read_text(encoding="utf-8"))
        p["parent"] = "已删除的父"
        prof_path.write_text(_j.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
        ok = sl.rebuild_child_prompt("子3")
        assert ok is False


# ============================================================
# 5. 层级展示
# ============================================================

class TestHierarchy(_IsolatedTest):
    def test_list_styles_parent_before_children(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子A", "d")
            sl.extend_child_style("日系动漫", "子B", "d")
            sl.extend_child_style("子A", "孙A1", "d")
        names = [s["name"] for s in sl.list_styles()]
        jp_idx = names.index("日系动漫")
        after = names[jp_idx:]
        # 日系动漫 后必须紧跟 子A/子B/孙A1 中的一个（顺序可能因深度优先不同）
        assert "日系动漫" in after[0]
        assert any(c in after[1:] for c in ("子A", "子B", "孙A1"))

    def test_indented_name(self):
        top = sl.get_style("日系动漫")
        assert sl.indented_name(top) == "日系动漫"
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子C", "d")
        child = sl.get_style("子C")
        indented = sl.indented_name(child)
        assert "└─" in indented or "子C" in indented  # 至少有子名

    def test_get_children_direct_only(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("日系动漫", "子X", "d")
            sl.extend_child_style("日系动漫", "子Y", "d")
            sl.extend_child_style("子X", "孙X1", "d")
        children = sl.get_children("日系动漫")
        names = [c["name"] for c in children]
        assert "子X" in names and "子Y" in names
        assert "孙X1" not in names  # 只直接子


# ============================================================
# 6. 删除约束
# ============================================================

class TestDeleteConstraints(_IsolatedTest):
    def test_parent_with_children_rejected(self):
        """自定义父有子风格 → 删父抛错（内置先被 builtin 检查拦截，改用自定义父）。"""
        sl.create_style_manual("自定义顶级父", "d", "提示词足够长。")
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("自定义顶级父", "子", "d")
        with self.assertRaises(StyleLabError) as cm:
            sl.delete_style("自定义顶级父")
        assert "子风格" in str(cm.exception)

    def test_after_delete_all_children_parent_ok(self):
        sl.create_style_manual("顶级父", "d", "提示词足够长。")
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_CHILD):
            sl.extend_child_style("顶级父", "子A", "d")
            sl.extend_child_style("顶级父", "子B", "d")
        with self.assertRaises(StyleLabError):
            sl.delete_style("顶级父")
        sl.delete_style("子A")
        sl.delete_style("子B")
        sl.delete_style("顶级父")  # 现在可以
        assert sl._find_style_dir("顶级父") is None

    def test_builtin_still_undeletable(self):
        sl.create_style_manual("自定义", "d", "提示词足够长。")
        with self.assertRaises(StyleLabError):
            sl.delete_style("日系动漫")  # 内置不可删（即使它没有子）


# ============================================================
# 7. 反哺 & 重新提炼
# ============================================================

class TestFeedbackAndRefine(_IsolatedTest):
    def test_feedback_increments_ref_count(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_EXTRACT):
            sl.extract_style_from_images("反哺测试", "d", [_mkimg("r"), _mkimg("g")])
        for _ in range(3):
            sl.feedback_image("反哺测试", _mkimg("b"))
        p = sl.get_style("反哺测试")
        assert len(p["reference_filenames"]) == 5

    def test_refine_success_updates_version(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_EXTRACT):
            sl.extract_style_from_images("提炼测试", "d", [_mkimg("r"), _mkimg("g")])
        p_before = sl.get_style("提炼测试")
        old_prompt = p_before["style_prompt"]
        # 反哺几张（add_reference 会累加 version）
        for _ in range(3):
            sl.feedback_image("提炼测试", _mkimg("b"))
        old_version = sl.get_style("提炼测试")["version"]
        # 重新提炼
        new_json = json.loads(AI_GOOD_EXTRACT)
        new_json["style_prompt"] = old_prompt + "【提炼追加】"
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=json.dumps(new_json)):
            p_after = sl.refine_from_references("提炼测试")
        assert p_after["version"] == old_version + 1
        assert "【提炼追加】" in p_after["style_prompt"]

    def test_refine_failure_raises_and_preserves(self):
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=AI_GOOD_EXTRACT):
            sl.extract_style_from_images("失败测试", "d", [_mkimg("r")])
        before = sl.get_style("失败测试")
        old_prompt = before["style_prompt"]
        old_version = before["version"]
        with patch.object(sl.ark_chat, "call_ark_chat", return_value=None):
            with self.assertRaises(StyleLabError):
                sl.refine_from_references("失败测试")
        after = sl.get_style("失败测试")
        assert after["style_prompt"] == old_prompt
        assert after["version"] == old_version


# ============================================================
# 8. 参考图转换专项（app._gr_files_to_pil_list）
# ============================================================

class TestGrFilesToPilList(unittest.TestCase):
    """测试 app._gr_files_to_pil_list 对 Gradio 真实返回的兼容。"""

    def setUp(self):
        # 让 modules 都能被 import
        pass

    def _get_fn(self):
        # 延迟 import 避免顶层导入触发 app 的 Blocks 构建
        from app import _gr_files_to_pil_list
        return _gr_files_to_pil_list

    def test_single_path_string(self):
        fn = self._get_fn()
        tmp_path = Path(tempfile.mktemp(suffix=".png"))
        _mkimg("red").save(tmp_path)
        try:
            result = fn(str(tmp_path))
            assert len(result) == 1
            assert isinstance(result[0], Image.Image)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_path_list_strings(self):
        fn = self._get_fn()
        paths = []
        for i, c in enumerate(["red", "green", "blue"]):
            p = Path(tempfile.mktemp(suffix=f"_{i}.png"))
            _mkimg(c).save(p)
            paths.append(str(p))
        try:
            result = fn(paths)
            assert len(result) == 3
        finally:
            for p in paths:
                Path(p).unlink(missing_ok=True)

    def test_simulated_filedata_object(self):
        fn = self._get_fn()
        tmp_path = Path(tempfile.mktemp(suffix=".png"))
        _mkimg("orange").save(tmp_path)
        try:
            # 模拟 gradio.data_classes.FileData：用带 .path 属性的 SimpleNamespace
            fake_fd = SimpleNamespace(path=str(tmp_path), url="", size=123, orig_name="test.png", mime_type="image/png")
            result = fn(fake_fd)
            assert len(result) == 1
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_filedata_list(self):
        fn = self._get_fn()
        objs = []
        for c in ["cyan", "magenta"]:
            p = Path(tempfile.mktemp(suffix=".png"))
            _mkimg(c).save(p)
            objs.append(SimpleNamespace(path=str(p)))
        try:
            result = fn(objs)
            assert len(result) == 2
        finally:
            for o in objs:
                Path(o.path).unlink(missing_ok=True)

    def test_bytes_input(self):
        fn = self._get_fn()
        buf = io.BytesIO()
        _mkimg("white").save(buf, format="PNG")
        result = fn(buf.getvalue())
        assert len(result) == 1

    def test_passthrough_pil(self):
        fn = self._get_fn()
        img = _mkimg("blue")
        result = fn(img)
        assert len(result) == 1
        # 不是同一对象（函数内 .copy()）
        assert result[0] is not img

    def test_mixed_list_bad_item_skipped(self):
        fn = self._get_fn()
        # 一个真实路径 + 一个不存在路径 + 一个 PIL → 好的两项被保留、坏项被跳过
        good_path = Path(tempfile.mktemp(suffix=".png"))
        _mkimg("red").save(good_path)
        bad_path = "/nonexistent/path/xyz.png"
        pil_img = _mkimg("green")
        try:
            result = fn([str(good_path), bad_path, pil_img, None])
            # 好的两项 + bad_path 被跳过 + None 被跳过 = 2
            assert len(result) == 2
        finally:
            good_path.unlink(missing_ok=True)

    def test_none_empty(self):
        fn = self._get_fn()
        assert fn(None) == []
        assert fn([]) == []


if __name__ == "__main__":
    # 真实运行并打印完整输出
    unittest.main(verbosity=2)
