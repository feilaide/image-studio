"""创作内容前置审核：本地词表 + 归一化，不进模型、不建 run。

边界：
- 只审文字 prompt，不做图片侧审核；
- 不接第三方审核 API，不联网；
- 命中词不回显、不写进日志。
"""

from __future__ import annotations

import json
import unicodedata
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DENYLIST_PATH = BASE_DIR / "data" / "moderation_denylist.txt"
MODERATION_LOG = BASE_DIR / "runs" / "moderation.jsonl"

BLOCK_MESSAGE = "这段描述里含有不适合生成的内容，请换一种说法"

# 零宽字符：\u200b~\u200d、\ufeff
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)

# path → {"mtime": float, "value": tuple[str, ...]}
_TERMS_CACHE: dict[str, dict] = {}


class ModerationError(Exception):
    """命中拦截，消息为中文，可直接给用户看。"""


def normalize(text: str) -> str:
    """去空白/零宽字符、全角转半角、英文转小写，用于匹配。"""
    raw = unicodedata.normalize("NFKC", str(text or ""))
    raw = raw.translate(_ZERO_WIDTH)
    raw = "".join(ch for ch in raw if not ch.isspace())
    return raw.lower()


def load_terms(path=None) -> list[str]:
    """读词表：一行一个，# 开头是注释，空行跳过；按 mtime 缓存。"""
    target = Path(path) if path is not None else DENYLIST_PATH
    key = str(target)
    try:
        signature = target.stat().st_mtime
    except OSError:
        return []

    cached = _TERMS_CACHE.get(key)
    if cached is not None and cached.get("mtime") == signature:
        return list(cached.get("value") or ())

    try:
        text = target.read_text(encoding="utf-8")
    except OSError:
        return []

    terms = tuple(
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    _TERMS_CACHE[key] = {"mtime": signature, "value": terms}
    return list(terms)


def check_text(text: str, *, extra_terms=None) -> None:
    """命中即抛 ModerationError；不打印、不回显命中词。"""
    haystack = normalize(text)
    if not haystack:
        return

    terms = load_terms()
    if extra_terms:
        terms.extend(str(item) for item in extra_terms)

    for term in terms:
        needle = normalize(term)
        if needle and needle in haystack:
            raise ModerationError(BLOCK_MESSAGE)


def check_brief(brief) -> None:
    """把 goal / extra_text / style / hotspot.event 拼起来送 check_text。"""
    extra = getattr(brief, "extra", None) or {}
    extra_text = str(extra.get("extra_text") or "") if isinstance(extra, dict) else ""

    hotspot = getattr(brief, "hotspot", None) or {}
    event = str(hotspot.get("event") or "") if isinstance(hotspot, dict) else ""

    text = "\n".join(
        [
            str(getattr(brief, "goal", "") or ""),
            extra_text,
            str(getattr(brief, "style", "") or ""),
            event,
        ]
    )
    check_text(text)


def log_block(kind: str, text_len: int, path=None) -> None:
    """把“被拦了一次”记进 runs/moderation.jsonl：只记时间、类别、长度，不记原文。"""
    target = Path(path) if path is not None else MODERATION_LOG
    record = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": str(kind),
        "len": int(text_len),
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # 记录失败不影响主流程
        return
