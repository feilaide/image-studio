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
    if not LEGACY_STYLES_PATH.exists():
        return 0
    try:
        legacy = json.loads(LEGACY_STYLES_PATH.read_text(encoding="utf-8"))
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
            "style_prompt": cfg.get("prompt", style_name),
            "reference_filenames": [],
            "source": "migrated",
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
    """返回全部风格档案的简要列表，内置在前、自定义在后，按名称排序。
    每项至少含 name, type, parent, description；可选含 style_prompt（预览用）。"""
    ensure_lab()
    result: list[dict] = []
    for type_, base in (("builtin", BUILTIN_DIR), ("custom", CUSTOM_DIR)):
        if not base.exists():
            continue
        for child in sorted(base.iterdir()):
            if not child.is_dir():
                continue
            profile_path = child / "profile.json"
            if not profile_path.exists():
                continue
            try:
                data = json.loads(profile_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            result.append({
                "name": data.get("name", child.name),
                "type": data.get("type", type_),
                "parent": data.get("parent"),
                "description": data.get("description", ""),
            })
    # 内置在前，各自按名称排序
    builtin = sorted([s for s in result if s["type"] == "builtin"], key=lambda s: s["name"])
    custom = sorted([s for s in result if s["type"] == "custom"], key=lambda s: s["name"])
    return builtin + custom


def get_style(name: str) -> dict:
    """按名称取完整 profile dict。找不到抛 StyleLabError。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    profile = _load_profile(dir_path)
    # 校验 features 完整
    profile.setdefault("features", {k: [] for k in FEATURE_KEYS})
    profile["features"] = _ensure_features_complete(profile["features"])
    return profile


def get_style_prompt(name: str) -> str:
    """取风格的 style_prompt。找不到抛 StyleLabError。"""
    profile = get_style(name)
    prompt = profile.get("style_prompt", "")
    if not prompt or not prompt.strip():
        raise StyleLabError(f"风格「{name}」的 style_prompt 为空")
    return prompt.strip()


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
        "style_prompt": style_prompt.strip(),
        "reference_filenames": [],
        "source": "manual",
        "created_at": now,
        "updated_at": now,
        "version": 1,
    }
    _save_profile(dir_path, profile)
    return profile


def update_style(name: str, fields: dict) -> dict:
    """更新自定义风格的 description / style_prompt / features。
    内置风格抛 StyleLabError；更新后刷新 updated_at。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    if type_ == "builtin":
        raise StyleLabError("内置风格不可修改")

    profile = _load_profile(dir_path)
    updatable = {"description", "style_prompt", "features"}
    now = _now_iso()
    changed = False
    for k, v in fields.items():
        if k in updatable:
            if k == "features":
                profile["features"] = _ensure_features_complete(v)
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
    """删除自定义风格（整个文件夹）。内置风格抛 StyleLabError。不存在也抛。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    if type_ == "builtin":
        raise StyleLabError("内置风格不可删除")
    if dir_path.exists():
        shutil.rmtree(dir_path, ignore_errors=True)


def add_reference(name: str, pil_image: Image.Image) -> dict:
    """给已存在风格追加一张参考图（按编号），更新 reference_filenames。"""
    ensure_lab()
    found = _find_style_dir(name)
    if found is None:
        raise StyleLabError(f"风格「{name}」不存在")
    type_, dir_path = found
    profile = _load_profile(dir_path)

    refs_dir = dir_path / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)

    # 算出下一个编号
    existing = profile.get("reference_filenames", []) or []
    max_index = 0
    for rel in existing:
        m = re.search(r"(\d+)", Path(rel).name)
        if m:
            max_index = max(max_index, int(m.group(1)))
    new_index = max_index + 1

    rel_path = _save_reference(pil_image, refs_dir, new_index)
    existing.append(rel_path)
    profile["reference_filenames"] = existing
    profile["updated_at"] = _now_iso()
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
        "style_prompt": style_prompt,
        "reference_filenames": ref_filenames,
        "source": "ai_extract",
        "created_at": now,
        "updated_at": now,
        "version": 1,
    }
    _save_profile(dir_path, profile)
    return profile


# ============================================================
# 渲染 prompt 构建（为 v21 继承预留）
# ============================================================

def build_render_prompt(name: str, extra: str = "") -> str:
    """本版本直接返回风格 style_prompt；extra 非空时安全拼接。
    为 v21 风格继承统一入口预留。"""
    prompt = get_style_prompt(name)
    if extra and extra.strip():
        prompt = f"{prompt}。{extra.strip()}"
    return prompt
