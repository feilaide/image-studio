"""头像存取（纯函数，不依赖 Gradio）：裁成 256×256 方图、双槽位轮换、路径兜底。

边界：
- 只读写 base_dir/assets/avatar/ 下的两个固定槽位，不改默认头像；
- 任何异常都返回 ''，由调用方决定提示什么；
- 不联网、不调模型。
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageOps

AVATAR_SIZE = 256
AVATAR_MAX_BYTES = 8 * 1024 * 1024
AVATAR_REL_DIR = "assets/avatar"
DEFAULT_AVATAR_REL = "assets/logo_danta_wing_art.png"

_SLOT_A = "user_avatar_a.jpg"
_SLOT_B = "user_avatar_b.jpg"


def _target_slot(folder: Path) -> Path:
    """两个槽位轮换：同一路径换图会被浏览器缓存，所以来回写 a / b。"""
    a = folder / _SLOT_A
    b = folder / _SLOT_B
    if not a.exists():
        return a
    if not b.exists():
        return b
    return b if a.stat().st_mtime >= b.stat().st_mtime else a


def save_avatar_image(src, *, base_dir, max_bytes: int = AVATAR_MAX_BYTES) -> str:
    """把 src 裁成 256×256 JPEG 存进 assets/avatar/，返回相对路径；失败返回 ''。"""
    try:
        source = Path(str(src))
        if not source.is_file():
            return ""
        if source.stat().st_size > int(max_bytes):
            return ""

        folder = Path(base_dir) / AVATAR_REL_DIR
        os.makedirs(folder, exist_ok=True)
        target = _target_slot(folder)

        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
        image = ImageOps.fit(
            image, (AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS, centering=(0.5, 0.4)
        )
        image.save(target, "JPEG", quality=90, optimize=True)
        return f"{AVATAR_REL_DIR}/{target.name}"
    except Exception:
        return ""


def resolve_avatar_path(saved, *, base_dir) -> str:
    """saved 是 BrowserState 里的相对路径：文件还在就用它，否则回默认头像。"""
    text = str(saved or "").strip()
    if text:
        candidate = Path(base_dir) / text
        try:
            if candidate.is_file():
                return text
        except OSError:
            pass
    return DEFAULT_AVATAR_REL
