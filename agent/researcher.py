"""109 号：梗百科 + 梗研究（离线优先的「梗要素卡」）。

123 号：真实模式接联网检索（Bing 中文 → LLM 依据检索结果提炼，带 sources 与检索日期，本地缓存 7 天）。

边界：
- 先查本地梗库 `data/meme_lore/lore.json`，命中就是纯本地匹配，不算调模型；
- mock / 没注入 chat_fn 一律不出网；`web=False` 可强制只走本地 + 模型记忆；
- 真调模型的那一步只吃注入的 `chat_fn`，异常/乱码一律回退；
- 不接搜索 API 之外的网络、不生成图片。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from modules import ark_chat

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LORE_PATH = PROJECT_ROOT / "data" / "meme_lore" / "lore.json"
# 123 号：联网检索结果的本地缓存（7 天有效）
CACHE_DIR = PROJECT_ROOT / "data" / "meme_lore" / "cache"
CACHE_TTL_DAYS = 7

LORE_SYSTEM = """你是中文互联网梗的考据助手，只输出 JSON，不要解释、不要代码块。字段：
{"title":"梗的名字（≤24 字）","gist":"这个梗是什么、为什么火（≤120 字）",
"points":["要素 1","要素 2","要素 3"],"must_include":["画面里必须出现的视觉锚点"],
"captions":["可以用的字幕 1","字幕 2","字幕 3"],"sources":["来源链接 1","来源链接 2"]}
规则：
- 优先依据给你的「网页检索结果」里的信息（玩家原话、梗的出处、技能机制细节），不要凭空编造检索结果里没有的剧情；检索结果和你的旧知识冲突时以检索结果为准。
- 拿不准或检索结果与这条梗无关 → 输出空对象 {}，不要硬凑。
- sources 填你实际用到的链接（只能从给到的结果里挑）；不低俗、不涉政、不出现真人明星与真实品牌 logo。"""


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


# ----------------------------------------------------------------------
# 123 号：联网检索 + 本地缓存
# ----------------------------------------------------------------------


def _cache_path(text: str) -> Path:
    """归一化 query 的 sha1 前 12 位 → 缓存文件路径。"""
    normalized = " ".join(str(text or "").split())
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]
    return Path(CACHE_DIR) / f"{digest}.json"


def _cache_fresh(day_text, today: str) -> bool:
    """缓存是否在 7 天内（坏日期按过期处理）。"""
    try:
        cached = date.fromisoformat(str(day_text))
        now = date.fromisoformat(str(today))
    except Exception:
        return False
    age = (now - cached).days
    return 0 <= age <= CACHE_TTL_DAYS


def _read_cache(text: str, today: str) -> dict:
    """读缓存：命中且未过期返回卡（带 cached=True），否则 {}。"""
    path = _cache_path(text)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    card = data.get("card")
    if not isinstance(card, dict) or not str(card.get("title") or "").strip():
        return {}
    if not _cache_fresh(data.get("date"), today):
        return {}
    cached = dict(card)
    cached["cached"] = True
    return cached


def _write_cache(text: str, today: str, card: dict) -> None:
    """写缓存；任何失败静默（缓存只是加速，不能影响出图）。"""
    try:
        path = _cache_path(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"query": str(text), "date": today, "card": card}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        return


def _search(text: str, search_fn=None) -> list[dict]:
    """调搜索（默认 modules.web_search.search_web）；异常/脏数据一律 []。"""
    if search_fn is None:
        from modules import web_search

        search_fn = web_search.search_web
    try:
        results = search_fn(text)
    except Exception:
        return []
    if not isinstance(results, list):
        return []
    return [item for item in results if isinstance(item, dict)][:6]


def _web_user_prompt(text: str, today: str, results: list[dict]) -> str:
    lines = [f"今天是 {today}。请依据下面的网页检索结果（标题｜摘要｜链接｜日期）提炼这条热梗："]
    for index, item in enumerate(results, start=1):
        lines.append(
            f"{index}. {item.get('title', '')}｜{item.get('snippet', '')}｜"
            f"{item.get('url', '')}｜{item.get('date', '')}"
        )
    lines.append(f"用户说：{text}")
    return "\n".join(lines)


def _web_card(text: str, today: str, *, chat_fn=None, search_fn=None) -> dict:
    """联网检索 → LLM 提炼卡（source="web"）；检索为空 / 失败都返回 {}。"""
    results = _search(text, search_fn)
    if not results:
        return {}
    caller = chat_fn or ark_chat.call_ark_chat
    try:
        answer = caller(LORE_SYSTEM, _web_user_prompt(text, today, results))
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
    sources = [
        str(item.get("url") or "").strip()
        for item in results
        if str(item.get("url") or "").strip()
    ][:4]
    return {
        "id": "",
        "title": title,
        "gist": str(data.get("gist") or "").strip(),
        "points": _as_list(data.get("points")),
        "must_include": _as_list(data.get("must_include")),
        "captions": _as_list(data.get("captions")),
        "sources": sources,
        "source": "web",
        "checked_at": today,
    }


def _llm_card(text: str, chat_fn=None) -> dict:
    """旧逻辑：没有检索结果时靠模型凭记忆写卡（source="llm"）。"""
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


def research(
    text: str,
    *,
    mock: bool = False,
    chat_fn=None,
    lore_path=None,
    web=None,
    force_web: bool = False,
    search_fn=None,
    today=None,
) -> dict:
    """文字 → 梗要素卡：缓存 → 本地梗库 → 联网检索 → 模型凭记忆。

    - `web=None` 时自动 = not mock（mock 永不出网）；
    - `force_web=True`：即使本地梗库命中也要联网查一次新鲜细节；
    - 回退链：缓存 → 本地梗库 → 联网卡 → 模型凭记忆卡 → {}（force_web 时最后再回退本地）。
    """
    content = str(text or "").strip()
    if not content:
        return {}

    use_web = (not mock) if web is None else bool(web)
    force = bool(force_web) and use_web
    day = str(today or date.today().isoformat())

    # 1) 缓存（仅真实联网模式；force_web 要查新鲜细节，跳过缓存）
    if use_web and not force:
        cached = _read_cache(content, day)
        if cached:
            return cached

    # 2) 本地梗库（force_web 时先跳过，去查新鲜细节）
    matched = match_lore(content, load_lore(lore_path))
    if matched and not force:
        return lore_card(matched[0])

    # 3) mock 永不出网
    if mock:
        return {}

    # 4) 联网检索 + LLM 提炼 → 写缓存
    if use_web:
        card = _web_card(content, day, chat_fn=chat_fn, search_fn=search_fn)
        if card:
            _write_cache(content, day, card)
            return card

    # 5) 回退：模型凭记忆（force_web 且本地已命中时直接回本地卡，永远不比为真时更差）
    if not (force and matched):
        card = _llm_card(content, chat_fn=chat_fn)
        if card:
            return card

    # 6) force_web 失败也永远不比为真时更差
    if matched:
        return lore_card(matched[0])
    return {}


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
    # 123 号：联网检索来的卡标出来源与检索日期
    if str(data.get("source") or "") == "web" and data.get("sources"):
        hosts: list[str] = []
        for url in data["sources"]:
            host = urlparse(str(url)).netloc
            if host and host not in hosts:
                hosts.append(host)
        if hosts:
            lines.append(
                f"- 来源（联网检索 · {data.get('checked_at') or ''}）：{'、'.join(hosts)}"
            )
    return "\n".join(lines)
