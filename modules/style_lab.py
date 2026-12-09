"""风格库（Style Lab）：风格档案 CRUD、AI 提炼、内置风格迁移。

本模块不依赖任何其他业务模块；AI 提炼通过 ark_chat 多模态实现。
所有异常统一抛 StyleLabError(Exception)，消息为中文。

目录结构：
    style_library/
        ├── .gitkeep
        ├── _builtin/          # 内置风格（迁移自 presets/styles.json）
        └── _custom/           # 用户自建风格

每个风格文件夹内含 profile.json 和可选 refs/ 参考图目录。
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from modules import ark_chat

BASE_DIR = Path(__file__).parent.parent
LIB_DIR = BASE_DIR / "style_library"
BUILTIN_DIR = LIB_DIR / "_builtin"
CUSTOM_DIR = LIB_DIR / "_custom"
LEGACY_STYLES_PATH = BASE_DIR / "presets" / "styles.json"

# 动态读取，支持测试时 monkey-patch 模块级常量
def _LEGACY() -> Path:
    return globals()["LEGACY_STYLES_PATH"]

MAX_REF_LONG_EDGE = 1024  # 参考图长边上限
REF_JPEG_QUALITY = 88

# profile.json 七个 features key（不可缺）
FEATURE_KEYS = ["color", "lighting", "line_brush", "material", "rendering", "composition", "mood"]


class StyleLabError(Exception):
    """风格库统一异常，消息为中文。"""


# ============================================================
# 路径 & 工具函数
# ============================================================

def ensure_dirs() -> None:
    """确保 style_library 目录树存在。幂等。"""
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    BUILTIN_DIR.mkdir(parents=True, exist_ok=True)
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    gitkeep = LIB_DIR / ".gitkeep"
    if not gitkeep.exists():
        gitkeep.touch()


def _safe_name(name: str) -> str:
    """把非法字符 / 空白替换为下划线，用作风格文件夹名。"""
    clean = re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip())
    return clean or "style"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _compute_id(style_name: str, type_: str) -> str:
    if type_ == "builtin":
        return "builtin_" + _safe_name(style_name)
    raw = f"{style_name}__{_now_iso()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _profile_dir(type_: str, name: str) -> Path:
    """返回该风格对应的文件夹路径（内置 or 自定义）。"""
    base = BUILTIN_DIR if type_ == "builtin" else CUSTOM_DIR
    # 内置风格文件夹名按 legacy slug；自定义按 safe_name
    folder = _safe_name(name) if type_ == "custom" else _safe_name(name)
    return base / folder


def _find_style_dir(name: str) -> tuple[str, Path] | None:
    """按名称查找风格，返回 (type, dir) 或 None。"""
    for type_, base in (("builtin", BUILTIN_DIR), ("custom", CUSTOM_DIR)):
        if not base.exists():
            continue
        for child in base.iterdir():
            if child.is_dir():
                profile_path = child / "profile.json"
                if profile_path.exists():
                    try:
                        data = json.loads(profile_path.read_text(encoding="utf-8"))
                        if data.get("name") == name:
                            return type_, child
                    except Exception:
                        continue
    return None


def _load_profile(folder: Path) -> dict:
    p = folder / "profile.json"
    if not p.exists():
        raise StyleLabError(f"profile.json 不存在于 {folder}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise StyleLabError(f"profile.json 解析失败：{e}")


def _save_profile(folder: Path, profile: dict) -> None:
    ensure_dirs()
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "profile.json"
    p.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")


def _pil_to_data_url(img: Image.Image) -> str:
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > MAX_REF_LONG_EDGE:
        ratio = MAX_REF_LONG_EDGE / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=REF_JPEG_QUALITY, optimize=True)
    b64 = __import__("base64").b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _save_reference(img: Image.Image, refs_dir: Path, index: int) -> str:
    """保存一张参考图到 refs_dir，长边缩到 MAX_REF_LONG_EDGE，JPEG。
    返回相对路径字符串如 'refs/001.jpg'。"""
    refs_dir.mkdir(parents=True, exist_ok=True)
    save = img.copy()
    w, h = save.size
    if max(w, h) > MAX_REF_LONG_EDGE:
        ratio = MAX_REF_LONG_EDGE / max(w, h)
        save = save.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    filename = f"{index:03d}.jpg"
    save_path = refs_dir / filename
    save.save(save_path, format="JPEG", quality=REF_JPEG_QUALITY, optimize=True)
    return f"refs/{filename}"


def _ensure_features_complete(features: Any) -> dict:
    """把任意 features dict 补全为七维度齐整的结构。AI 没返回的维度给空数组。"""
    out: dict[str, list[str]] = {}
    if isinstance(features, dict):
        for k in FEATURE_KEYS:
            v = features.get(k, [])
            if isinstance(v, list):
                out[k] = [str(x).strip() for x in v if str(x).strip()]
            else:
                out[k] = []
    else:
        for k in FEATURE_KEYS:
            out[k] = []
    return out


# ============================================================
# 内置风格迁移
# ============================================================

def migrate_builtin_styles() -> int:
    """从 presets/styles.json 迁移 8 个内置风格到 _builtin/。
    已存在的跳过，不重复迁移。返回本次迁移数量。"""
    ensure_dirs()
    legacy_path = _LEGACY()
    if not legacy_path.exists():
        return 0
    try:
        legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
    except Exception:
        return 0

    count = 0
    for style_name, cfg in legacy.items():
        dir_path = _profile_dir("builtin", style_name)
        profile_path = dir_path / "profile.json"
        if profile_path.exists():
            continue  # 已迁移
        profile = {
            "id": _compute_id(style_name, "builtin"),
            "name": style_name,
            "type": "builtin",
            "parent": None,
            "description": cfg.get("description", ""),
            "features": {k: [] for k in FEATURE_KEYS},
            "variation_features": {k: [] for k in FEATURE_KEYS},
            "style_prompt": cfg.get("prompt", style_name),
            "reference_filenames": [],
            "source": "migrated",
            "lineage": [style_name],
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "version": 1,
        }
        _save_profile(dir_path, profile)
        count += 1
    return count


def ensure_lab() -> None:
    """启动入口：确保目录 + 确保内置风格已迁移。幂等。"""
    ensure_dirs()
    migrate_builtin_styles()


# ============================================================
# 查询 & 读取
# ============================================================

def list_styles() -> list[dict]:
    """返回全部风格档案的简要列表。

    排序：先内置按深度优先（顶级父在前、子紧随其后），再自定义同样深度优先。
    每项含 name, type, parent, description, lineage, has_children。
    """
    ensure_lab()
    # 先收集全部 parent→[child] 映射 + 顶级列表
    all_profiles: list[dict] = []
    for type_, base in (("builtin", BUILTIN_DIR), ("custom", CUSTOM_DIR)):
        if not base.exists():
            continue
        for child in base.iterdir():
            if not child.is_dir():
                continue
            pp = child / "profile.json"
            if not pp.exists():
                continue
            try:
                data = json.loads(pp.read_text(encoding="utf-8"))
            except Exception:
                continue
            all_profiles.append(data)

    children_map: dict[str, list[str]] = {}  # parent_name → [child_names]
    for p in all_profiles:
        parent = p.get("parent")
        if parent:
            children_map.setdefault(parent, []).append(p["name"])

    def _depth_first_roots(roots: list[str]) -> list[dict]:
        """给定顶级风格名列表，深度优先返回简要 dict 列表。"""
        out: list[dict] = []
        seen: set[str] = set()

        def _walk(name: str):
            if name in seen:
                return
            seen.add(name)
            prof = next((p for p in all_profiles if p.get("name") == name), None)
            if prof is None:
                return
            out.append({
                "name": prof.get("name"),
                "type": prof.get("type"),
                "parent": prof.get("parent"),
                "description": prof.get("description", ""),
                "lineage": prof.get("lineage", [name]),
                "has_children": bool(children_map.get(name)),
            })
            for child_name in sorted(children_map.get(name, [])):
                _walk(child_name)

        for r in roots:
            _walk(r)
        return out

    builtin_roots = sorted([p["name"] for p in all_profiles if p.get("type") == "builtin" and not p.get("parent")])
    custom_roots = sorted([p["name"] for p in all_profiles if p.get("type") == "custom" and not p.get("parent")])
    return _depth_first_roots(builtin_roots) + _depth_first_roots(custom_roots)


def indented_name(profile_or_dict: dict) -> str:
    """顶级返回原名；子风格返回缩进形式（深度≥2 按层级加符号）。"""
    lineage = profile_or_dict.get("lineage") or [profile_or_dict.get("name", "")]
    depth = len(lineage)
    name = profile_or_dict.get("name", "")
    if depth <= 1:
        return name
    prefix = "  " * (depth - 1) + "└─ "
    return prefix + name


def get_children(name: str) -> list[dict]:
    """返回所有直接子风格的简要 profile 列表。"""
    return [p for p in list_styles() if p.get("parent") == name]


def get_style(name: str) -> dict:
    """按名称取完整 profile dict。找不到抛 StyleLabError。

    v20 兼容：自动补全 variation_features、lineage、parent 字段。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    profile = _load_profile(dir_path)
    # 兼容补全
    profile.setdefault("features", {k: [] for k in FEATURE_KEYS})
    profile["features"] = _ensure_features_complete(profile["features"])
    profile.setdefault("variation_features", {k: [] for k in FEATURE_KEYS})
    profile["variation_features"] = _ensure_features_complete(profile["variation_features"])
    profile.setdefault("parent", None)
    profile.setdefault("lineage", [profile.get("name", name)])
    return profile


def get_style_prompt(name: str) -> str:
    """取风格的 style_prompt。找不到抛 StyleLabError。"""
    profile = get_style(name)
    prompt = profile.get("style_prompt", "")
    if not prompt or not prompt.strip():
        raise StyleLabError(f"风格「{name}」的 style_prompt 为空")
    return prompt.strip()


def get_style_refs(name: str, limit: int | None = None) -> list[Path]:
    """返回该风格参考图的路径列表（仅存在的文件，按 profile 顺序，可 limit）。"""
    profile = get_style(name)
    found = _find_style_dir(name)
    if found is None:
        return []
    refs_dir = found[1] / "refs"
    paths: list[Path] = []
    for rel in (profile.get("reference_filenames") or []):
        p = refs_dir / Path(rel).name
        if p.is_file():
            paths.append(p)
            if limit is not None and len(paths) >= limit:
                break
    return paths


# ============================================================
# 创建 & 更新 & 删除
# ============================================================

def create_style_manual(name: str, description: str, style_prompt: str) -> dict:
    """纯文字创建自定义风格。重名抛 StyleLabError。source='manual'。"""
    ensure_lab()
    if not name or not name.strip():
        raise StyleLabError("风格名称不能为空")
    if not style_prompt or not style_prompt.strip():
        raise StyleLabError("style_prompt 不能为空")

    # 重名检查（builtlin + custom 都算）
    if _find_style_dir(name.strip()) is not None:
        raise StyleLabError(f"风格「{name.strip()}」已存在（同名风格不能重复创建）")

    now = _now_iso()
    dir_path = _profile_dir("custom", name.strip())
    profile = {
        "id": _compute_id(name.strip(), "custom"),
        "name": name.strip(),
        "type": "custom",
        "parent": None,
        "description": description.strip(),
        "features": {k: [] for k in FEATURE_KEYS},
        "variation_features": {k: [] for k in FEATURE_KEYS},
        "style_prompt": style_prompt.strip(),
        "reference_filenames": [],
        "source": "manual",
        "lineage": [name.strip()],
        "created_at": now,
        "updated_at": now,
        "version": 1,
    }
    _save_profile(dir_path, profile)
    return profile


def update_style(name: str, fields: dict) -> dict:
    """更新自定义风格的 description / style_prompt / features / variation_features。
    内置风格抛 StyleLabError；更新后刷新 updated_at。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    if type_ == "builtin":
        raise StyleLabError("内置风格不可修改")

    profile = _load_profile(dir_path)
    updatable = {"description", "style_prompt", "features", "variation_features"}
    now = _now_iso()
    changed = False
    for k, v in fields.items():
        if k in updatable:
            if k in ("features", "variation_features"):
                profile[k] = _ensure_features_complete(v)
            elif isinstance(v, str):
                profile[k] = v.strip()
            else:
                profile[k] = v
            changed = True
    if changed:
        profile["updated_at"] = now
        if "version" in profile:
            profile["version"] = int(profile.get("version", 1)) + 1
    _save_profile(dir_path, profile)
    return profile


def delete_style(name: str) -> None:
    """删除自定义风格（整个文件夹）。
    内置风格抛 StyleLabError；有子风格的父也抛 StyleLabError（请先删子）。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    if type_ == "builtin":
        raise StyleLabError("内置风格不可删除")
    if get_children(name):
        raise StyleLabError("该风格存在子风格，请先删除其全部子风格")
    if dir_path.exists():
        shutil.rmtree(dir_path, ignore_errors=True)


def _normalize_ref_rel(rel_path: str) -> str:
    """只接受 refs/<文件名>，拒绝目录穿越与多级路径。"""
    rel = Path(str(rel_path))
    if rel.parent != Path("refs") or rel.name in ("", ".", ".."):
        raise StyleLabError(f"非法参考图路径：{rel_path}")
    return f"refs/{rel.name}"


def _dedupe_refs(refs: list) -> list[str]:
    """参考图列表去重（保持首次出现顺序）。"""
    seen = set()
    out = []
    for r in refs or []:
        s = str(r)
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def add_reference(name: str, pil_image: Image.Image, max_refs: int | None = None) -> dict:
    """给已存在风格追加一张参考图（按编号），更新 reference_filenames。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    profile = _load_profile(dir_path)

    refs_dir = dir_path / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)

    existing = _dedupe_refs(profile.get("reference_filenames", []) or [])
    if max_refs is not None and len(existing) >= max_refs:
        raise StyleLabError(f"每个风格最多 {max_refs} 张参考图")

    # 算出下一个编号：同时考虑 profile 与磁盘上已有文件，避免同名覆盖
    max_index = 0
    for rel in existing:
        m = re.search(r"(\d+)", Path(rel).name)
        if m:
            max_index = max(max_index, int(m.group(1)))
    try:
        for f in refs_dir.iterdir():
            m = re.search(r"(\d+)", f.stem)
            if m:
                max_index = max(max_index, int(m.group(1)))
    except OSError:
        pass
    new_index = max_index + 1

    rel_path = _save_reference(pil_image, refs_dir, new_index)
    existing.append(rel_path)
    profile["reference_filenames"] = _dedupe_refs(existing)
    profile["updated_at"] = _now_iso()
    profile["version"] = int(profile.get("version", 1)) + 1
    _save_profile(dir_path, profile)
    return profile


def remove_reference(name: str, rel_path: str) -> dict:
    """删除一张参考图：文件不存在也继续，仅要求 profile 条目存在。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    rel = _normalize_ref_rel(rel_path)
    profile = _load_profile(dir_path)
    refs = _dedupe_refs(profile.get("reference_filenames", []) or [])
    if rel not in refs:
        raise StyleLabError(f"参考图不存在：{rel_path}")

    refs = [r for r in refs if r != rel]
    p = dir_path / rel
    try:
        if p.is_file():
            p.unlink()
    except OSError:
        pass

    profile["reference_filenames"] = refs
    profile["updated_at"] = _now_iso()
    profile["version"] = int(profile.get("version", 1)) + 1
    _save_profile(dir_path, profile)
    return profile


def set_cover_reference(name: str, rel_path: str) -> dict:
    """把指定参考图移到 reference_filenames 第一位（封面）。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    rel = _normalize_ref_rel(rel_path)
    profile = _load_profile(dir_path)
    refs = _dedupe_refs(profile.get("reference_filenames", []) or [])
    if rel not in refs:
        raise StyleLabError(f"参考图不存在：{rel_path}")

    refs = [rel] + [r for r in refs if r != rel]
    profile["reference_filenames"] = refs
    profile["updated_at"] = _now_iso()
    profile["version"] = int(profile.get("version", 1)) + 1
    _save_profile(dir_path, profile)
    return profile


# ============================================================
# AI 提炼风格（多模态）
# ============================================================

_AI_EXTRACT_SYSTEM = """你是资深游戏 / 影视美术总监 + 风格分析专家，擅长从参考图中提炼可复用、可命名的统一画风。

任务：综合全部参考图，归纳它们共同的、稳定的视觉风格，并产出结构化风格档案。

必须输出的 JSON 对象（只输出 JSON，不要 Markdown 代码块、不要解释、不要多余文字）：

{
  "description": "一句话风格定位",
  "features": {
    "color": [],
    "lighting": [],
    "line_brush": [],
    "material": [],
    "rendering": [],
    "composition": [],
    "mood": []
  },
  "style_prompt": "80-150 字、可直接用于 AI 生图的完整中文风格描述，覆盖色彩、光影、笔触、材质、渲染质感与氛围，且能让该风格与其他风格明显区分"
}

要求：
- 只总结参考图里真实存在的共性特征，禁止编造图中没有的元素；多张图风格不一致时，以占主导的共性为准并在 description 体现
- features 每个维度给 2～4 个精炼短语
- style_prompt 必须是连贯的画面描述，不是关键词堆砌
"""


def extract_style_from_images(
    name: str,
    description: str,
    pil_images: list[Image.Image],
    user_hint: str = "",
) -> dict:
    """核心函数：用方舟多模态视觉模型看图提炼风格 → 保存完整档案。

    失败（AI 返回 None / JSON 非法 / 缺 style_prompt / 长度不合规）时抛 StyleLabError，
    且不写半成品档案。
    """
    ensure_lab()
    if not name or not name.strip():
        raise StyleLabError("风格名称不能为空")
    if not pil_images:
        raise StyleLabError("至少上传一张参考图")

    # 重名检查
    if _find_style_dir(name.strip()) is not None:
        raise StyleLabError(f"风格「{name.strip()}」已存在（同名风格不能重复创建）")

    # 构造 user prompt
    user_lines: list[str] = []
    if description.strip():
        user_lines.append(f"风格定位想法：{description.strip()}")
    if user_hint.strip():
        user_lines.append(f"补充说明：{user_hint.strip()}")
    user_lines.append("以下图片为风格参考图，请提炼统一画风：")
    for i in range(len(pil_images)):
        user_lines.append(f"第 {i + 1} 张参考图")
    user_prompt = "\n".join(user_lines)

    # 多模态 content
    extra_content = [
        {"type": "image_url", "image_url": {"url": _pil_to_data_url(img)}}
        for img in pil_images
    ]

    # 调 ark_chat
    raw = ark_chat.call_ark_chat(
        system_prompt=_AI_EXTRACT_SYSTEM,
        user_prompt=user_prompt,
        extra_user_content=extra_content,
        timeout=45,
    )
    if not raw or not raw.strip():
        raise StyleLabError("AI 提炼风格失败：方舟返回为空（可能未配置 ARK_API_KEY 或 ARK_EP_VISION）")

    # 解析 JSON
    parsed = ark_chat.extract_json(raw)
    if parsed is None or not isinstance(parsed, dict):
        raise StyleLabError(f"AI 提炼风格失败：返回内容不是合法 JSON（原始片段：{raw[:120]}...）")

    # 校验 style_prompt
    style_prompt = str(parsed.get("style_prompt", "")).strip()
    if not style_prompt:
        raise StyleLabError("AI 提炼风格失败：返回的 style_prompt 为空")

    # 构造完整 profile（features 补全）
    features = _ensure_features_complete(parsed.get("features"))
    desc_from_ai = str(parsed.get("description", "")).strip() or description.strip() or name.strip()

    now = _now_iso()
    dir_path = _profile_dir("custom", name.strip())
    # 先保存参考图，再写 profile（保证 refs/ 目录存在）
    refs_dir = dir_path / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    ref_filenames: list[str] = []
    for i, img in enumerate(pil_images):
        rel = _save_reference(img, refs_dir, i + 1)
        ref_filenames.append(rel)

    profile = {
        "id": _compute_id(name.strip(), "custom"),
        "name": name.strip(),
        "type": "custom",
        "parent": None,
        "description": desc_from_ai,
        "features": features,
        "variation_features": {k: [] for k in FEATURE_KEYS},
        "style_prompt": style_prompt,
        "reference_filenames": ref_filenames,
        "source": "ai_extract",
        "lineage": [name.strip()],
        "created_at": now,
        "updated_at": now,
        "version": 1,
    }
    _save_profile(dir_path, profile)
    return profile


# ============================================================
# 风格智能扩写（纯文本 → 规范风格）
# ============================================================

_AI_TEXT_EXPAND_SYSTEM = """你是资深游戏 / 影视美术总监，擅长把模糊、口语化的审美想法翻译成专业、可执行的统一画风。

输入是用户的简单描述，可能口语化、信息不全。你的任务：
- 保留并强化用户明确提到的关键词与感觉（不要丢掉用户真正想要的味道）
- 主动补全用户没说清的维度：色彩、光影、笔触/线条、材质、渲染质感、构图、氛围
- 输出必须是规范、专业、可直接用于 AI 生图的画风描述，而不是复述用户原话

必须输出的 JSON 对象（只输出 JSON，不要 Markdown 代码块、不要解释、不要多余文字）：

{
  "description": "一句话风格定位",
  "features": {
    "color": [],
    "lighting": [],
    "line_brush": [],
    "material": [],
    "rendering": [],
    "composition": [],
    "mood": []
  },
  "style_prompt": "80-150 字、可直接用于 AI 生图的完整中文风格描述，覆盖色彩、光影、笔触、材质、渲染质感与氛围，且能让该风格与其他风格明显区分"
}

要求：
- features 每个维度给 2～4 个精炼短语
- style_prompt 必须是连贯的画面描述，不是关键词堆砌
- 禁止空泛形容词（如只写"高级/好看"而不落到具体视觉特征）
- 禁止只复述用户原话
"""


def expand_style_from_text(brief: str, user_hint: str = "") -> dict:
    """用户简单描述 → AI 扩写规范风格。仅返回 dict 供预览，不落库。

    返回：{"description": str, "features": dict(7 维度), "style_prompt": str}
    失败（输入空 / 方舟返回空 / JSON 非法 / style_prompt 空）抛 StyleLabError。
    保存复用 create_style_manual，本函数不写档案。
    """
    if not brief or not brief.strip():
        raise StyleLabError("请先填写风格描述（一句话想法即可）")

    user_lines = [f"用户的简单描述：{brief.strip()}"]
    if user_hint and user_hint.strip():
        user_lines.append(f"补充说明：{user_hint.strip()}")
    user_lines.append("请据此扩写为规范、可执行的统一画风。")
    user_prompt = "\n".join(user_lines)

    raw = ark_chat.call_ark_chat(
        system_prompt=_AI_TEXT_EXPAND_SYSTEM,
        user_prompt=user_prompt,
        timeout=45,
    )
    if not raw or not raw.strip():
        raise StyleLabError("AI 扩写风格失败：方舟返回为空（可能未配置 ARK_API_KEY）")

    parsed = ark_chat.extract_json(raw)
    if parsed is None or not isinstance(parsed, dict):
        raise StyleLabError(f"AI 扩写风格失败：返回内容不是合法 JSON（原始片段：{raw[:120]}...）")

    style_prompt = str(parsed.get("style_prompt", "")).strip()
    if not style_prompt:
        raise StyleLabError("AI 扩写风格失败：返回的 style_prompt 为空")

    return {
        "description": str(parsed.get("description", "")).strip() or brief.strip(),
        "features": _ensure_features_complete(parsed.get("features")),
        "style_prompt": style_prompt,
    }


# ============================================================
# 渲染 prompt 构建（v21 继承后：子风格已是融合快照，零额外成本）
# ============================================================

def build_render_prompt(name: str, extra: str = "") -> str:
    """直接返回该风格自己的 style_prompt（子风格已是融合快照，不向上递归、不调 API）。
    extra 非空时末尾安全拼接。"""
    prompt = get_style_prompt(name)
    if extra and extra.strip():
        prompt = f"{prompt}。{extra.strip()}"
    return prompt


# ============================================================
# 子风格延展 / 继承谱系
# ============================================================

_CHILD_EXTEND_SYSTEM = """你是资深游戏 / 影视美术总监，擅长在同一大画风下设计同源、可辨识又各具主题的系列风格。

输入会给出：父风格的完整风格描述（共性基因）、用户希望的差异化方向、可选参考图。

硬性要求：
- 必须保留父风格的核心识别特征（让观众一眼认出属于同一大画风）
- 只在指定维度做变化，不得整体跑偏成另一种风格
- 差异要鲜明、主题化（例如材质、配色、题材氛围、光影基调的系列化变化），与父风格形成清晰区分

输出 JSON（只输出 JSON，不要 markdown / 解释 / 多余文字）：

{
  "description": "子风格一句话定位",
  "variation_features": {
    "color": [], "lighting": [], "line_brush": [],
    "material": [], "rendering": [], "composition": [], "mood": []
  },
  "style_prompt": "融合父风格可识别基因 + 本风格差异的完整连贯中文 prompt（80-180 字，可直接用于生图）"
}
"""


def _validate_parent(parent_name: str, child_name: str) -> None:
    """父风格必须存在且不能是子自己；禁止循环继承。不通过抛 StyleLabError。"""
    if not parent_name or not parent_name.strip():
        raise StyleLabError("父风格不能为空")
    if parent_name == child_name:
        raise StyleLabError("父风格不能与子风格同名")
    try:
        parent = get_style(parent_name)
    except StyleLabError:
        raise StyleLabError(f"父风格「{parent_name}」不存在")
    # 循环继承：子风格名字若已出现在父风格 lineage 里
    lineage = parent.get("lineage") or [parent_name]
    if child_name in lineage:
        raise StyleLabError(f"循环继承禁止：「{child_name}」已在父风格 lineage {lineage} 里")


def _rules_fallback_child(parent_profile: dict, variation_desc: str) -> dict:
    """AI 失败时的规则兜底：把 variation_desc 简单归类进 mood + 规则拼接 prompt。"""
    variation_features = {k: [] for k in FEATURE_KEYS}
    variation_features["mood"] = [variation_desc] if variation_desc.strip() else []
    parent_prompt = parent_profile.get("style_prompt", "")
    desc = variation_desc.strip() or f"（{parent_profile.get('name', '')} 的系列子风格）"
    style_prompt = f"{parent_prompt}；在此基础上，{desc}" if parent_prompt else desc
    return {
        "description": f"{parent_profile.get('name', '')} · {desc}",
        "variation_features": variation_features,
        "style_prompt": style_prompt,
    }


def extend_child_style(
    parent_name: str,
    child_name: str,
    variation_desc: str,
    pil_images: list[Image.Image] | None = None,
    user_hint: str = "",
) -> tuple[dict, bool]:
    """在父风格下延展出一个子风格档案。

    成功返回 (profile, False)；AI 失败走规则兜底时返回 (profile, True) 标注 fallback=True。
    参数错误（重名 / 父不存在 / 循环继承）直接抛 StyleLabError，不兜底。

    参考图可选：若有，按 v20 逻辑存入 refs/ 并记录 reference_filenames。
    """
    ensure_lab()
    if not child_name or not child_name.strip():
        raise StyleLabError("子风格名称不能为空")
    if not variation_desc or not variation_desc.strip():
        raise StyleLabError("差异化描述不能为空（至少一句话说明与父风格的不同）")
    _validate_parent(parent_name.strip(), child_name.strip())

    # 重名检查（内置 + 自定义都算）
    if _find_style_dir(child_name.strip()) is not None:
        raise StyleLabError(f"子风格「{child_name.strip()}」已存在（同名不能重复创建）")

    parent = get_style(parent_name.strip())
    parent_prompt = parent.get("style_prompt", "")
    parent_features = parent.get("features", {}) or {}

    # —— 构造 AI 请求 ——
    feature_lines = [f"  {k}: {', '.join(v) if v else '无'}" for k, v in parent_features.items()]
    feature_text = "\n".join(feature_lines)

    user_lines = [
        f"【父风格名称】{parent.get('name')}",
        f"【父风格 style_prompt（共性基因）】{parent_prompt}",
        f"【父风格 features】\n{feature_text}",
        f"【差异化方向（本次子风格要做的变化）】{variation_desc.strip()}",
    ]
    if user_hint.strip():
        user_lines.append(f"【补充说明】{user_hint.strip()}")
    if pil_images:
        user_lines.append(f"【参考图】共 {len(pil_images)} 张，第 1 张...第 {len(pil_images)} 张")
    else:
        user_lines.append("【参考图】本次无参考图，只给文字描述。")
    user_prompt = "\n".join(user_lines)

    extra_content = [
        {"type": "image_url", "image_url": {"url": _pil_to_data_url(img)}}
        for img in (pil_images or [])
    ]

    now = _now_iso()
    new_lineage = list(parent.get("lineage") or [parent_name.strip()]) + [child_name.strip()]
    dir_path = _profile_dir("custom", child_name.strip())
    refs_dir = dir_path / "refs"

    ref_filenames: list[str] = []
    fallback = False
    parsed = None

    # —— 调 AI ——
    raw = ark_chat.call_ark_chat(
        system_prompt=_CHILD_EXTEND_SYSTEM,
        user_prompt=user_prompt,
        extra_user_content=extra_content if extra_content else None,
        timeout=45,
    )
    if raw and raw.strip():
        parsed = ark_chat.extract_json(raw)

    if parsed and isinstance(parsed, dict):
        style_prompt = str(parsed.get("style_prompt", "")).strip()
        if style_prompt:
            vf = _ensure_features_complete(parsed.get("variation_features"))
            desc = str(parsed.get("description", "")).strip() or variation_desc.strip()
            ref_filenames = []
            if pil_images:
                refs_dir.mkdir(parents=True, exist_ok=True)
                for i, img in enumerate(pil_images):
                    ref_filenames.append(_save_reference(img, refs_dir, i + 1))
            profile = {
                "id": _compute_id(child_name.strip(), "custom"),
                "name": child_name.strip(),
                "type": "custom",
                "parent": parent_name.strip(),
                "description": desc,
                "features": {k: [] for k in FEATURE_KEYS},  # 子风格 features 留空（完整的是 variation_features + 继承）
                "variation_features": vf,
                "style_prompt": style_prompt,
                "reference_filenames": ref_filenames,
                "source": "child_extend",
                "lineage": new_lineage,
                "created_at": now,
                "updated_at": now,
                "version": 1,
            }
            _save_profile(dir_path, profile)
            return profile, False

    # —— AI 失败，规则兜底 ——
    fb = _rules_fallback_child(parent, variation_desc.strip())
    fallback = True
    ref_filenames = []
    if pil_images:
        refs_dir.mkdir(parents=True, exist_ok=True)
        for i, img in enumerate(pil_images):
            ref_filenames.append(_save_reference(img, refs_dir, i + 1))
    profile = {
        "id": _compute_id(child_name.strip(), "custom"),
        "name": child_name.strip(),
        "type": "custom",
        "parent": parent_name.strip(),
        "description": fb["description"],
        "features": {k: [] for k in FEATURE_KEYS},
        "variation_features": fb["variation_features"],
        "style_prompt": fb["style_prompt"],
        "reference_filenames": ref_filenames,
        "source": "child_extend",
        "lineage": new_lineage,
        "created_at": now,
        "updated_at": now,
        "version": 1,
    }
    _save_profile(dir_path, profile)
    return profile, True


def rebuild_child_prompt(name: str) -> bool:
    """基于父风格当前最新 profile + 子风格 variation_features，
    重新调 AI 刷新 style_prompt（用于父风格养成后子风格同步）。

    成功更新 style_prompt / updated_at / version+1，返回 True。
    任一环节失败（非子风格 / 父不存在 / AI 返回空 / 坏 JSON / 异常）
    均返回 False，保持原快照不动、不抛异常。
    """
    try:
        child = get_style(name)
    except StyleLabError:
        return False
    parent_name = child.get("parent")
    if not parent_name:
        return False  # 顶级风格不用重建

    try:
        parent = get_style(parent_name)
    except StyleLabError:
        return False

    # 拼 variation_desc：把 variation_features 各维度拼成自然语言
    vf = child.get("variation_features") or {}
    parts: list[str] = []
    label_map = {
        "color": "色彩/主色",
        "lighting": "光影",
        "line_brush": "线条/笔触",
        "material": "材质",
        "rendering": "渲染/质感",
        "composition": "构图",
        "mood": "氛围",
    }
    for k in FEATURE_KEYS:
        vals = vf.get(k) or []
        if vals:
            label = label_map.get(k, k)
            parts.append(f"{label}：{', '.join(vals)}")
    variation_desc = "；".join(parts) or child.get("description", "")

    parent_prompt = parent.get("style_prompt", "")

    user_lines = [
        f"【父风格名称】{parent.get('name')}",
        f"【父风格 style_prompt（最新共性基因）】{parent_prompt}",
        f"【父风格 features（最新）】",
    ]
    for k in FEATURE_KEYS:
        v = (parent.get("features") or {}).get(k, [])
        user_lines.append(f"  {k}: {', '.join(v) if v else '无'}")
    user_lines += [
        f"【子风格当前 variation_features】",
    ]
    for k in FEATURE_KEYS:
        v = vf.get(k, [])
        user_lines.append(f"  {k}: {', '.join(v) if v else '无'}")
    user_lines += [
        f"【子风格差异化方向（汇总）】{variation_desc}",
        "请重新写一段融合父风格最新共性基因 + 子风格差异化的完整 style_prompt，输出 JSON（含 description / variation_features / style_prompt）。",
    ]

    raw = ark_chat.call_ark_chat(
        system_prompt=_CHILD_EXTEND_SYSTEM,
        user_prompt="\n".join(user_lines),
        extra_user_content=None,
        timeout=45,
    )
    if not raw or not raw.strip():
        return False

    parsed = ark_chat.extract_json(raw)
    if parsed is None or not isinstance(parsed, dict):
        return False

    new_prompt = str(parsed.get("style_prompt", "")).strip()
    if not new_prompt:
        return False

    # 落盘
    now = _now_iso()
    found = _find_style_dir(name)
    if found is None:
        return False
    type_, folder = found
    child["style_prompt"] = new_prompt
    child["updated_at"] = now
    child["version"] = int(child.get("version", 1)) + 1
    # AI 可能刷新了 variation_features，给机会但不强求
    new_vf = parsed.get("variation_features")
    if isinstance(new_vf, dict) and any(v for v in new_vf.values()):
        child["variation_features"] = _ensure_features_complete(new_vf)
    new_desc = str(parsed.get("description", "")).strip()
    if new_desc:
        child["description"] = new_desc
    _save_profile(folder, child)
    return True


def feedback_image(name: str, pil_image: Image.Image) -> dict:
    """把试渲染结果反哺为风格的参考图（复用 add_reference）。返回更新后的 profile。"""
    return add_reference(name, pil_image)


def refine_from_references(name: str) -> dict:
    """基于该风格全部参考图（取最近 8 张）重新调多模态模型刷新档案。

    顶级风格：刷新 features + style_prompt（source 保持 ai_extract/migrated/manual）。
    子风格：保持 parent + variation_features，只刷新 style_prompt。
    AI 失败抛 StyleLabError，保留旧档案不动。
    """
    ensure_lab()
    profile = get_style(name)
    dir_path = _find_style_dir(name)
    if dir_path is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, folder = dir_path

    # 取最近 8 张参考图
    refs_dir = folder / "refs"
    ref_names = profile.get("reference_filenames", []) or []
    recent = ref_names[-8:]
    pil_imgs: list[Image.Image] = []
    for rel in recent:
        p = refs_dir / Path(rel).name
        if p.exists():
            try:
                pil_imgs.append(Image.open(p).copy())
            except Exception:
                pass
    if not pil_imgs:
        raise StyleLabError("该风格没有参考图可重新提炼")

    is_child = bool(profile.get("parent"))

    if is_child:
        # 子风格：让 AI 基于参考图 + variation 重写融合 prompt
        variation_desc_parts = []
        for k, v in (profile.get("variation_features") or {}).items():
            if v:
                variation_desc_parts.append(f"{k}: {', '.join(v)}")
        variation_desc = "；".join(variation_desc_parts) or profile.get("description", "")
        parent = get_style(profile["parent"])
        parent_prompt = parent.get("style_prompt", "")
        user_prompt = (
            f"【父风格 style_prompt】{parent_prompt}\n"
            f"【子风格 variation_features】{variation_desc}\n"
            f"【子风格名称】{name}\n"
            f"【任务】基于以下参考图（第 1 张...第 {len(pil_imgs)} 张），重新写一段融合父基因 + 差异变化的完整 style_prompt。"
        )
    else:
        # 顶级风格：重新提炼
        user_prompt = f"风格名称：{name}。\n以下是参考图（第 1 张...第 {len(pil_imgs)} 张），请重新提炼完整的 features + style_prompt。"

    extra_content = [
        {"type": "image_url", "image_url": {"url": _pil_to_data_url(img)}}
        for img in pil_imgs
    ]
    system = _CHILD_EXTEND_SYSTEM if is_child else _AI_EXTRACT_SYSTEM

    raw = ark_chat.call_ark_chat(
        system_prompt=system, user_prompt=user_prompt,
        extra_user_content=extra_content, timeout=45,
    )
    if not raw:
        raise StyleLabError("AI 重新提炼失败：方舟返回为空，保留旧档案")

    parsed = ark_chat.extract_json(raw)
    if parsed is None or not isinstance(parsed, dict):
        raise StyleLabError(f"AI 返回不是合法 JSON，保留旧档案")

    new_prompt = str(parsed.get("style_prompt", "")).strip()
    if not new_prompt:
        raise StyleLabError("AI 返回 style_prompt 为空，保留旧档案")

    # 写入
    now = _now_iso()
    profile["style_prompt"] = new_prompt
    profile["updated_at"] = now
    profile["version"] = int(profile.get("version", 1)) + 1
    if not is_child:
        profile["features"] = _ensure_features_complete(parsed.get("features"))
    else:
        # 子风格 variation_features 可能也变，保留旧的更合理；如果 AI 给了新的 variation_features 则更新
        new_vf = parsed.get("variation_features")
        if isinstance(new_vf, dict) and any(v for v in new_vf.values()):
            profile["variation_features"] = _ensure_features_complete(new_vf)

    _save_profile(folder, profile)
    return profile
