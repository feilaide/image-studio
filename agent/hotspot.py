"""热点候选：只读本地 data/meme_db.json，归一化后供 Brief / Plan / 生成提示词使用。

边界：
- 不联网：只在默认 loader 里调用 modules.trending.load_db()；
- 不写库：normalize / load_candidates / get_candidate 都是纯读；
- 可注入 loader，测试用 fixture 完全离线。
"""

from __future__ import annotations

from pathlib import Path

from modules import trending

DEFAULT_LIMIT = 30
MAX_LIMIT = 50

DENYLIST_PATH = Path(__file__).resolve().parent.parent / "data" / "hotspot_denylist.txt"

# 内容安全：命中任一即不可用作创作提示词（词表不对外展示）
UNSAFE_KEYWORDS = (
    # 类别词
    "政治人物",
    "敏感事件",
    "色情",
    "裸照",
    "暴力",
    "血腥",
    "恐怖袭击",
    "枪击",
    "自杀",
    "毒品",
    "赌博",
    "嫖娼",
    "杀人",
    # 通用政治 / 公共事务流程词
    "政治",
    "政府",
    "主席",
    "总统",
    "首相",
    "外交",
    "访问",
    "会见",
    "会谈",
    "选举",
    "就职",
    "国会",
    "人大",
    "政协",
    "国务院",
    "联合国",
    "峰会",
    "书记",
    "部长",
    "市长",
    "省长",
    "抵达北京",
    "访华",
    "抵京",
    "领导人",
    "元首",
    "会晤",
    "国事访问",
)

_SAFE_FIELDS = ("event", "meme_point", "role", "scene", "source")
_RESEARCH_FIELDS = ("summary", "subjects", "meme_points", "visual_elements")

_DENYLIST_CACHE: dict = {"mtime": None, "value": ()}


def _load_denylist() -> tuple[str, ...]:
    """读本地 denylist；文件不存在/读失败返回空；忽略空行和 # 注释。"""
    try:
        signature = DENYLIST_PATH.stat().st_mtime
    except OSError:
        return ()

    if _DENYLIST_CACHE.get("mtime") == signature:
        return _DENYLIST_CACHE.get("value") or ()

    try:
        text = DENYLIST_PATH.read_text(encoding="utf-8")
    except OSError:
        return ()

    words = tuple(
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    _DENYLIST_CACHE["mtime"] = signature
    _DENYLIST_CACHE["value"] = words
    return words


def _candidate_text(candidate: dict | None) -> str:
    """逐字段拼文本：基础字段 + elements + research_brief 的关键子字段。"""
    data = candidate if isinstance(candidate, dict) else {}
    if not data:
        return ""

    parts = [_text(data.get(field)) for field in _SAFE_FIELDS]

    elements = data.get("elements")
    if isinstance(elements, list):
        for item in elements:
            if isinstance(item, dict):
                parts.append(_text(item.get("name")))
                parts.append(_text(item.get("meaning")))
            else:
                parts.append(_text(item))

    research = data.get("research_brief")
    if isinstance(research, dict):
        for key in _RESEARCH_FIELDS:
            value = research.get(key)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        parts.append(_text(item.get("name")))
                        parts.append(_text(item.get("meaning")))
                    else:
                        parts.append(_text(item))
            elif isinstance(value, str):
                parts.append(_text(value))

    return " ".join(part for part in parts if part).strip()


def _text(value) -> str:
    return str(value if value is not None else "").strip()


def _int(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _elements(value) -> list[str]:
    """元素统一成名字列表；dict 取 name，字符串直接用。"""
    if not isinstance(value, list):
        return []
    names: list[str] = []
    for item in value:
        if isinstance(item, dict):
            name = _text(item.get("name"))
        else:
            name = _text(item)
        if name:
            names.append(name)
    return names


def normalize(row: dict) -> dict:
    """把库里的一条记录洗成固定字段，返回新 dict，不改原 row。"""
    data = dict(row or {})
    research = data.get("research_brief")
    research = dict(research) if isinstance(research, dict) else {}
    confidence = _text(data.get("research_confidence")) or _text(research.get("confidence"))
    return {
        "id": _text(data.get("id")),
        "event": _text(data.get("event")),
        "source": _text(data.get("source")),
        "style": _text(data.get("style")),
        "meme_point": _text(data.get("meme_point")),
        "role": _text(data.get("role")),
        "scene": _text(data.get("scene")),
        "elements": _elements(data.get("elements")),
        "research_brief": research,
        "confidence": confidence,
        "hot_value": _int(data.get("hot_value")),
        "updated_at": _text(data.get("updated_at")),
    }


def is_safe(candidate: dict | None) -> bool:
    """event/梗点/主角/场景/来源/元素/调研任一命中词表或本地 denylist → False。"""
    text = _candidate_text(candidate)
    if not text:
        return False
    words = tuple(UNSAFE_KEYWORDS) + _load_denylist()
    return not any(word in text for word in words)


def load_candidates(limit: int = DEFAULT_LIMIT, *, loader=None) -> list[dict]:
    """按 hot_value 降序、updated_at 降序兜底，返回前 limit 条。"""
    fetch = loader if loader is not None else trending.load_db
    try:
        rows = fetch() or []
    except Exception:
        return []

    items = [normalize(row) for row in rows if isinstance(row, dict)]
    items = [item for item in items if item["event"]]
    items = [item for item in items if is_safe(item)]
    items.sort(key=lambda item: (item["hot_value"], item["updated_at"]), reverse=True)

    try:
        size = int(limit)
    except (TypeError, ValueError):
        size = DEFAULT_LIMIT
    size = max(1, min(MAX_LIMIT, size))
    return items[:size]


def get_candidate(candidate_id: str, *, loader=None) -> dict | None:
    """按 id 精确查找；找不到返回 None。"""
    key = _text(candidate_id)
    if not key:
        return None
    for item in load_candidates(MAX_LIMIT, loader=loader):
        if item["id"] == key:
            return item
    return None


def to_prompt_block(candidate: dict | None, *, max_chars: int = 400) -> str:
    """把候选转成简洁多行提示词块；无 event 且无 query 时返回空串。"""
    data = candidate if isinstance(candidate, dict) else {}
    event = _text(data.get("event"))
    query = _text(data.get("query"))

    lines: list[str] = []
    if event:
        lines.append(f"热点事件：{event}")
        source = _text(data.get("source"))
        if source:
            lines.append(f"来源：{source}")
        meme_point = _text(data.get("meme_point"))
        if meme_point:
            lines.append(f"梗点：{meme_point}")
        role = _text(data.get("role"))
        if role:
            lines.append(f"主角：{role}")
        scene = _text(data.get("scene"))
        if scene:
            lines.append(f"场景：{scene}")
        elements = _elements(data.get("elements"))
        if elements:
            lines.append("元素：" + "、".join(elements[:5]))
    elif query:
        lines.append(f"热点关键词：{query}")
    else:
        return ""

    text = "\n".join(lines)
    try:
        limit = int(max_chars)
    except (TypeError, ValueError):
        limit = 400
    if limit <= 0:
        return ""
    if len(text) > limit:
        text = text[: max(1, limit - 1)].rstrip() + "…"
    return text


def to_goal(candidate: dict) -> str:
    """给“用这个热点起稿”生成一句中文目标。"""
    data = candidate if isinstance(candidate, dict) else {}
    event = _text(data.get("event")) or _text(data.get("query")) or "当下热点"
    goal = f"围绕热点「{event}」创作一张有传播点的图"
    style = _text(data.get("style"))
    if style:
        goal += f"，风格：{style}"
    return goal


def label(candidate: dict) -> str:
    """下拉框文案：事件（来源），事件截 30 字。"""
    data = candidate if isinstance(candidate, dict) else {}
    event = _text(data.get("event")) or _text(data.get("query")) or "未命名热点"
    source = _text(data.get("source"))
    short = event[:30]
    return f"{short}（{source}）" if source else short


DIRECTION_IDS = ("faithful", "contrast", "poster")


def suggest_directions(candidate: dict | None, *, limit: int = 3) -> list[dict]:
    """把一个热点候选拆成 2–3 个可执行的创作方向。

    返回 [{"id","label","goal","extra"}, ...]；candidate 不安全/为空返回 []。
    纯规则，不调用模型、不联网。
    """
    if not is_safe(candidate):
        return []

    data = candidate if isinstance(candidate, dict) else {}
    event = _text(data.get("event")) or _text(data.get("query")) or "当下热点"
    role = _text(data.get("role"))
    scene = _text(data.get("scene"))
    meme_point = _text(data.get("meme_point"))

    # 梗点缺失时逐级降级：角色+场景 → 通用补充
    base_extra = meme_point or "；".join(part for part in (role, scene) if part) or f"围绕{event}，画面优先"
    contrast_extra = f"{meme_point}；夸张但不丑化" if meme_point else "夸张但不丑化，反差要一眼看懂"
    poster_extra = f"{meme_point}；画面不要求文字" if meme_point else "主角居中、场景压暗；画面不要求文字"

    directions = [
        {
            "id": "faithful",
            "label": "还原热点",
            "goal": to_goal(data),
            "extra": base_extra,
        },
        {
            "id": "contrast",
            "label": "反差喜剧",
            "goal": f"围绕「{event}」做反差：让主角在热点场景里做与预期相反的动作",
            "extra": contrast_extra,
        },
        {
            "id": "poster",
            "label": "传播海报",
            "goal": f"围绕「{event}」做海报式构图：主角居中、场景做背景、突出梗点",
            "extra": poster_extra,
        },
    ]

    try:
        size = int(limit)
    except (TypeError, ValueError):
        size = 3
    size = max(1, min(3, size))
    return directions[:size]
