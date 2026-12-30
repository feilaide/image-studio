"""109 号：梗百科 + 梗研究（离线优先的「梗要素卡」）。

边界：
- 先查本地梗库 `data/meme_lore/lore.json`，命中就是纯本地匹配，不算调模型；
- 没命中：mock / 没注入 chat_fn 一律返回空卡，永不出网；
- 真调模型的那一步只吃注入的 `chat_fn`，异常/乱码一律 `{}`；
- 不接搜索 API、不发 HTTP、不生成图片。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from modules import ark_chat

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LORE_PATH = PROJECT_ROOT / "data" / "meme_lore" / "lore.json"

LORE_SYSTEM = """你是中文互联网梗的考据助手，只输出 JSON，不要解释、不要代码块。字段：
{"title":"梗的名字（≤24 字）","gist":"这个梗是什么、为什么火（≤120 字）",
"points":["要素 1","要素 2","要素 3"],"must_include":["画面里必须出现的视觉锚点"],
"captions":["可以用的字幕 1","字幕 2","字幕 3"]}
规则：
- 只依据你确知的公开热梗；拿不准就输出空对象 {}，不要编造来源和细节。
- 不低俗、不涉政、不出现真人明星与真实品牌 logo。"""


def load_lore(path: Path | None = None) -> list[dict]:
    """读梗库 entries；文件缺失 / JSON 坏 / 没 entries 都返回空列表，不抛。"""
    target = Path(path) if path is not None else LORE_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    return [item for item in entries if isinstance(item, dict)]


def _score(entry: dict, text: str) -> int:
    """按别名命中打分：别名 ≥2 字且出现就累加其长度（命中越长越靠前）。"""
    total = 0
    for alias in entry.get("aliases") or []:
        name = str(alias or "").strip()
        if len(name) >= 2 and name in text:
            total += len(name)
    return total


def match_lore(text: str, entries: list[dict] | None = None) -> list[dict]:
    """在文本里找梗：返回最多 2 条，按命中强度倒序。"""
    content = str(text or "")
    if not content.strip():
        return []
    pool = load_lore() if entries is None else list(entries or [])
    scored: list[tuple[int, dict]] = []
    for entry in pool:
        if not isinstance(entry, dict):
            continue
        score = _score(entry, content)
        if score > 0:
            scored.append((score, entry))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _, entry in scored[:2]]


def lore_card(entry: dict) -> dict:
    """梗库条目 → 统一「梗要素卡」。"""
    data = entry if isinstance(entry, dict) else {}
    return {
        "id": str(data.get("id") or ""),
        "title": str(data.get("title") or ""),
        "gist": str(data.get("gist") or ""),
        "points": [str(item) for item in (data.get("points") or []) if str(item).strip()],
        "must_include": [
            str(item) for item in (data.get("visual_symbols") or []) if str(item).strip()
        ],
        "captions": [str(item) for item in (data.get("captions") or []) if str(item).strip()],
        "sources": [str(item) for item in (data.get("sources") or []) if str(item).strip()],
        "source": "lore",
    }


def _extract_json(text) -> dict:
    """照 ideator 的容错：去 ``` 围栏，取第一个 { 到最后一个 }。"""
    raw = str(text or "").strip()
    if not raw:
        return {}
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(raw[start : end + 1])
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _as_list(value, limit: int = 6) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    items = [str(item).strip() for item in value if str(item).strip()]
    return items[:limit]


def research(text: str, *, mock: bool = False, chat_fn=None, lore_path=None) -> dict:
    """文字 → 梗要素卡：先查梗库；没命中再问模型。

    - mock 永不出网；
    - 真实模式默认用方舟 chat（没配 key / 失败都静默回空卡）。
    """
    matched = match_lore(text, load_lore(lore_path))
    if matched:
        return lore_card(matched[0])

    if mock:
        return {}

    caller = chat_fn or ark_chat.call_ark_chat
    try:
        answer = caller(LORE_SYSTEM, f"用户说：{text}")
    except Exception:
        return {}
    if not answer:
        return {}

    data = _extract_json(answer)
    if not data:
        return {}
    title = str(data.get("title") or "").strip()
    if not title:
        return {}
    return {
        "id": "",
        "title": title,
        "gist": str(data.get("gist") or "").strip(),
        "points": _as_list(data.get("points")),
        "must_include": _as_list(data.get("must_include")),
        "captions": _as_list(data.get("captions")),
        "sources": [],
        "source": "llm",
    }


def format_card(card: dict) -> str:
    """给对话回执用的纯文本；没有卡片返回空串。"""
    data = card if isinstance(card, dict) else {}
    title = str(data.get("title") or "").strip()
    if not title:
        return ""

    lines = [f"**我理解的梗**：《{title}》"]
    gist = str(data.get("gist") or "").strip()
    if gist:
        lines[0] += f"—— {gist}"
    points = [str(item) for item in (data.get("points") or [])][:3]
    if points:
        lines.append("- 要点：" + "；".join(points))
    must = [str(item) for item in (data.get("must_include") or [])]
    if must:
        lines.append("- 画面要有：" + "、".join(must))
    captions = [str(item) for item in (data.get("captions") or [])][:3]
    if captions:
        lines.append("- 字幕备选：" + " / ".join(captions))
    return "\n".join(lines)
