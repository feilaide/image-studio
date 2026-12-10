"""梗元素库：每个元素含 name / description / 可选参考图。

目录结构：
    elements/
        ├── .db.json              # 所有元素元数据（JSON 数组）
        ├── 大飞鼠.png             # 每个元素可选一张参考图
        ├── BLG_吉祥物.png
        └── ...

用法：
    from modules.elements import save_element, list_elements, load_element, delete_element
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

BASE_DIR = Path(__file__).parent.parent
ELEM_DIR = BASE_DIR / "elements"
DB_PATH = ELEM_DIR / ".db.json"

MAX_REFERENCE_SIZE = 720  # 参考图长边上限，避免上传太大的图


def _ensure_dir() -> None:
    ELEM_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists():
        DB_PATH.write_text("[]", encoding="utf-8")


def _load_db() -> list[dict]:
    _ensure_dir()
    try:
        return json.loads(DB_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_db(elems: list[dict]) -> None:
    _ensure_dir()
    DB_PATH.write_text(json.dumps(elems, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe_filename(name: str) -> str:
    import re
    clean = re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip())
    return clean or "element"


def save_element(
    name: str,
    description: str = "",
    reference_img: Image.Image | None = None,
    source: str | None = None,
) -> dict:
    """新增一个梗元素到元素库。如果同名已存在则更新（保留 created_at）。

    source 为 None 时保留原记录的来源（老记录没有则按空串）；传字符串则 strip 后写入。
    返回: 完整元素 dict（name, description, source, reference_filename, created_at, updated_at）。
    """
    _ensure_dir()
    if not name or not name.strip():
        raise ValueError("元素名称不能为空")

    now = datetime.now().isoformat(timespec="seconds")
    elems = _load_db()

    existing = next((e for e in elems if e["name"] == name.strip()), None)

    reference_filename = existing.get("reference_filename") if existing else ""

    if source is None:
        source_value = existing.get("source", "") if existing else ""
    else:
        source_value = source.strip()

    if reference_img is not None:
        # 缩放参考图（长边限制），存 PNG
        img = reference_img.copy()
        w, h = img.size
        long_edge = max(w, h)
        if long_edge > MAX_REFERENCE_SIZE:
            ratio = MAX_REFERENCE_SIZE / long_edge
            img = img.resize((int(w * ratio), int(h * ratio)))
        filename = _safe_filename(name) + ".png"
        img_path = ELEM_DIR / filename
        img.save(img_path, "PNG")
        reference_filename = filename

    elem = {
        "name": name.strip(),
        "description": description.strip(),
        "source": source_value,
        "reference_filename": reference_filename,
        "created_at": existing.get("created_at", now) if existing else now,
        "updated_at": now,
    }

    if existing:
        existing.update(elem)
    else:
        elems.append(elem)

    _save_db(elems)
    return elem


def list_elements() -> list[dict]:
    """返回全部元素元数据，按名称排序。"""
    return sorted(_load_db(), key=lambda e: e.get("name", ""))


def load_element(name: str) -> tuple[dict, Image.Image | None]:
    """按名称加载元素：返回 (元数据, 参考图 PIL.Image 或 None)。找不到抛 KeyError。"""
    elems = _load_db()
    elem = next((e for e in elems if e["name"] == name), None)
    if elem is None:
        raise KeyError(f"元素「{name}」不存在")

    img = None
    ref = elem.get("reference_filename", "")
    if ref:
        img_path = ELEM_DIR / ref
        if img_path.exists():
            try:
                img = Image.open(img_path).copy()
            except Exception:
                img = None
    return elem, img


def delete_element(name: str) -> bool:
    """删除元素。返回是否成功（没找到也返回 False）。"""
    elems = _load_db()
    target = next((e for e in elems if e["name"] == name), None)
    if target is None:
        return False
    ref = target.get("reference_filename", "")
    if ref:
        ref_path = ELEM_DIR / ref
        if ref_path.exists():
            ref_path.unlink(missing_ok=True)
    new_list = [e for e in elems if e["name"] != name]
    _save_db(new_list)
    return True


def has_reference(name: str) -> bool:
    """元素是否有参考图。"""
    elems = _load_db()
    for e in elems:
        if e["name"] == name:
            ref = e.get("reference_filename", "")
            if ref and (ELEM_DIR / ref).exists():
                return True
    return False
