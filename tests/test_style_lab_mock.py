"""风格库 mock 测试 — 零真实 API 调用，全在临时目录。

运行：python -m pytest tests/test_style_lab_mock.py -v
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

import modules.style_lab as style_lab
from modules.style_lab import StyleLabError


# —— 每个测试独立临时目录 ——
@pytest.fixture(autouse=True)
def isolate_stylelib(monkeypatch, tmp_path):
    """把 style_lab 的 BASE_DIR/LIB_DIR 全部重定向到临时目录，测完清理。"""
    monkeypatch.setattr(style_lab, "LIB_DIR", tmp_path / "style_library")
    monkeypatch.setattr(style_lab, "BUILTIN_DIR", tmp_path / "style_library" / "_builtin")
    monkeypatch.setattr(style_lab, "CUSTOM_DIR", tmp_path / "style_library" / "_custom")
    monkeypatch.setattr(style_lab, "LEGACY_STYLES_PATH", Path(__file__).parent.parent / "presets" / "styles.json")
    yield


def _make_mini_image(color="red", size=(32, 32)):
    return Image.new("RGB", size, color)


# —— 1. ensure_dirs 幂等 ——
def test_ensure_dirs_idempotent():
    style_lab.ensure_dirs()
    assert style_lab.LIB_DIR.exists()
    assert style_lab.BUILTIN_DIR.exists()
    assert style_lab.CUSTOM_DIR.exists()
    assert (style_lab.LIB_DIR / ".gitkeep").exists()
    # 重复调用不应报错
    style_lab.ensure_dirs()
    style_lab.ensure_dirs()


# —— 2. migrate_builtin_styles ——
def test_migrate_builtin_count_and_fields():
    count = style_lab.migrate_builtin_styles()
    assert count == 8, f"应迁移 8 个内置风格，实际 {count}"

    # 每个内置风格 profile 字段齐全
    names = ["日系动漫", "吉卜力手绘", "古典油画", "水彩", "电影感", "3D皮克斯", "国风工笔", "赛博朋克"]
    for n in names:
        profile = style_lab.get_style(n)
        assert profile["type"] == "builtin"
        assert profile["parent"] is None
        assert profile["source"] == "migrated"
        assert "style_prompt" in profile and profile["style_prompt"]
        for k in style_lab.FEATURE_KEYS:
            assert k in profile["features"], f"{n} 缺 feature key {k}"

    # style_prompt 与原 styles.json 一致
    legacy = json.loads((Path(__file__).parent.parent / "presets" / "styles.json").read_text(encoding="utf-8"))
    for n in names:
        assert style_lab.get_style_prompt(n) == legacy[n]["prompt"]


def test_migrate_builtin_idempotent():
    c1 = style_lab.migrate_builtin_styles()
    assert c1 == 8
    c2 = style_lab.migrate_builtin_styles()
    assert c2 == 0, "已迁移时应跳过，返回 0"
    c3 = style_lab.migrate_builtin_styles()
    assert c3 == 0


# —— 3. extract_style_from_images（AI 提炼，mock ark_chat）——
_GOOD_AI_JSON = """{
  "description": "充满霓虹的未来都市赛博朋克风",
  "features": {
    "color": ["霓虹紫蓝", "金属银", "高对比"],
    "lighting": ["强对比冷光", "霓虹发光"],
    "line_brush": ["锐利硬边", "电子线条"],
    "material": ["金属光泽", "玻璃反光"],
    "rendering": ["高细节", "体积光"],
    "composition": ["广角透视", "中心主体"],
    "mood": ["紧张未来感"]
  },
  "style_prompt": "赛博朋克未来都市风格，霓虹紫蓝与金属银主导色调，强烈冷光对比，锐利电子线条，金属光泽与玻璃反光材质，高细节体积光渲染，广角透视构图，紧张而充满未来感的氛围。"
}"""


def test_extract_success_complete_profile():
    mini = _make_mini_image("cyan")
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value=_GOOD_AI_JSON):
        profile = style_lab.extract_style_from_images(
            name="我的赛博风",
            description="想做一个有霓虹的未来感风格",
            pil_images=[mini],
            user_hint="希望偏冷色调",
        )

    assert profile["type"] == "custom"
    assert profile["parent"] is None
    assert profile["source"] == "ai_extract"
    assert profile["style_prompt"] and len(profile["style_prompt"]) >= 40
    assert len(profile["reference_filenames"]) == 1
    assert profile["reference_filenames"][0] == "refs/001.jpg"
    for k in style_lab.FEATURE_KEYS:
        assert k in profile["features"]
    # ref 文件真实存在
    ref_dir = style_lab.CUSTOM_DIR / style_lab._safe_name("我的赛博风") / "refs"
    assert (ref_dir / "001.jpg").exists()


def test_extract_three_images_indexed_refs():
    imgs = [_make_mini_image("red"), _make_mini_image("green"), _make_mini_image("blue")]
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value=_GOOD_AI_JSON):
        profile = style_lab.extract_style_from_images(
            name="三色测试",
            description="",
            pil_images=imgs,
        )
    assert len(profile["reference_filenames"]) == 3
    assert profile["reference_filenames"][0] == "refs/001.jpg"
    assert profile["reference_filenames"][1] == "refs/002.jpg"
    assert profile["reference_filenames"][2] == "refs/003.jpg"


def test_extract_empty_features_padded():
    """AI 没返回 features 某些 key → 补全为空数组。"""
    incomplete = json.dumps({
        "description": "测试",
        "features": {"color": ["红"]},  # 缺其他 6 个 key
        "style_prompt": "这是一段足够长的风格提示词用于测试补全功能。"
    })
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value=incomplete):
        profile = style_lab.extract_style_from_images(
            name="补全测试", description="", pil_images=[_make_mini_image("white")],
        )
    for k in style_lab.FEATURE_KEYS:
        assert k in profile["features"]
        if k == "color":
            assert profile["features"][k] == ["红"]
        else:
            assert profile["features"][k] == []


def test_extract_fail_ai_returns_none():
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value=None):
        with pytest.raises(StyleLabError) as exc:
            style_lab.extract_style_from_images(
                name="none_test", description="", pil_images=[_make_mini_image("red")],
            )
    assert "方舟返回为空" in str(exc.value) or "失败" in str(exc.value)
    # 不应留下半成品档案
    assert style_lab._find_style_dir("none_test") is None


def test_extract_fail_ai_returns_bad_json():
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value="not json {{{"):
        with pytest.raises(StyleLabError) as exc:
            style_lab.extract_style_from_images(
                name="bad_json", description="", pil_images=[_make_mini_image("red")],
            )
    assert "不是合法 JSON" in str(exc.value) or "失败" in str(exc.value)
    assert style_lab._find_style_dir("bad_json") is None


def test_extract_fail_missing_style_prompt():
    bad = json.dumps({"description": "x", "features": {}})  # 没 style_prompt
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value=bad):
        with pytest.raises(StyleLabError) as exc:
            style_lab.extract_style_from_images(
                name="no_prompt", description="", pil_images=[_make_mini_image("red")],
            )
    assert "style_prompt" in str(exc.value)
    assert style_lab._find_style_dir("no_prompt") is None


def test_extract_fail_duplicate_name():
    style_lab.create_style_manual("已有风格", "x", "这是一段足够长的风格提示词用于测试重复创建。")
    with patch.object(style_lab.ark_chat, "call_ark_chat", return_value=_GOOD_AI_JSON):
        with pytest.raises(StyleLabError) as exc:
            style_lab.extract_style_from_images(
                name="已有风格", description="", pil_images=[_make_mini_image("red")],
            )
    assert "已存在" in str(exc.value)


# —— 4. create_style_manual ——
def test_create_manual_success():
    p = style_lab.create_style_manual("纯文字风格", "描述", "这是一段足够长的风格提示词用于测试手动创建功能。")
    assert p["type"] == "custom"
    assert p["source"] == "manual"
    assert p["style_prompt"]
    # 重名失败
    with pytest.raises(StyleLabError):
        style_lab.create_style_manual("纯文字风格", "", "另一段足够长的风格提示词。")


# —— 5. list_styles / get_style / get_style_prompt ——
def test_list_order_and_contains_both():
    style_lab.migrate_builtin_styles()
    style_lab.create_style_manual("自定义A", "d", "这是一段足够长的风格提示词。")
    style_lab.create_style_manual("自定义B", "d", "这是另一段足够长的风格提示词。")
    lst = style_lab.list_styles()
    names = [s["name"] for s in lst]
    # 内置在前
    assert names[0] == "3D皮克斯" or names[0] == "日系动漫"  # 内置按名称排序
    assert names[1] in ["3D皮克斯", "吉卜力手绘", "国风工笔", "古典油画", "日系动漫", "电影感", "水彩", "赛博朋克"]
    # 自定义在后
    assert names[-1] == "自定义B" or names[-1] == "自定义A"
    assert len(names) == 8 + 2


def test_get_style_hit_and_miss():
    style_lab.migrate_builtin_styles()
    p = style_lab.get_style("日系动漫")
    assert p["type"] == "builtin"
    with pytest.raises(StyleLabError):
        style_lab.get_style("不存在的风格")
    with pytest.raises(StyleLabError):
        style_lab.get_style_prompt("也不存在")


# —— 6. update_style / delete_style ——
def test_update_custom_block_builtin():
    style_lab.migrate_builtin_styles()
    style_lab.create_style_manual("可改风格", "old", "这是一段足够长的风格提示词。")
    # 自定义可改
    style_lab.update_style("可改风格", {"description": "新描述"})
    assert style_lab.get_style("可改风格")["description"] == "新描述"
    # 内置不可改
    with pytest.raises(StyleLabError) as exc:
        style_lab.update_style("日系动漫", {"description": "改改看"})
    assert "内置风格" in str(exc.value)


def test_delete_custom_block_builtin():
    style_lab.migrate_builtin_styles()
    style_lab.create_style_manual("可删风格", "d", "这是一段足够长的风格提示词。")
    style_lab.delete_style("可删风格")
    assert style_lab._find_style_dir("可删风格") is None
    # 内置不可删
    with pytest.raises(StyleLabError) as exc:
        style_lab.delete_style("日系动漫")
    assert "内置风格" in str(exc.value)
    # 不存在也抛
    with pytest.raises(StyleLabError):
        style_lab.delete_style("不存在")


# —— 7. add_reference ——
def test_add_reference_numbered():
    style_lab.create_style_manual("加图风格", "d", "这是一段足够长的风格提示词。")
    img1 = _make_mini_image("red")
    img2 = _make_mini_image("blue")
    p = style_lab.add_reference("加图风格", img1)
    assert p["reference_filenames"] == ["refs/001.jpg"]
    p = style_lab.add_reference("加图风格", img2)
    assert p["reference_filenames"] == ["refs/001.jpg", "refs/002.jpg"]


# —— 8. build_render_prompt ——
def test_build_render_prompt_simple_and_extra():
    style_lab.migrate_builtin_styles()
    p1 = style_lab.build_render_prompt("日系动漫")
    assert p1 == style_lab.get_style_prompt("日系动漫")
    p2 = style_lab.build_render_prompt("日系动漫", extra="加个烟雾效果")
    assert p2.endswith("加个烟雾效果")
    assert style_lab.get_style_prompt("日系动漫") in p2


# —— 9. 非 builtin 风格类型不影响迁移幂等 ——
def test_migrate_not_affected_by_custom():
    c1 = style_lab.migrate_builtin_styles()
    assert c1 == 8
    style_lab.create_style_manual("干扰自定义", "d", "这是一段足够长的风格提示词。")
    c2 = style_lab.migrate_builtin_styles()
    assert c2 == 0  # 不会重新迁移已存在的 8 个

    # 确认 8 个仍齐全
    builtin_count = sum(1 for s in style_lab.list_styles() if s["type"] == "builtin")
    assert builtin_count == 8
