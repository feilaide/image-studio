"""热榜抓取 + AI 深化梗图创作方案。

可用源（2026-11-16 实测）：
    ✅ B站热榜    api.bilibili.com/x/web-interface/ranking/v2
    ✅ 抖音热榜    www.douyin.com/aweme/v1/web/hot/search/list  （需 Desktop UA + Referer）
    ✅ 百度热搜    top.baidu.com/api/board?platform=wise          （需 iPhone UA）
    ❌ 微博/知乎  反爬拦住，降级跳过

AI 深化：复用 .env 的 ARK_EP_VISION（它是 Seed 2.1 turbo，能做对话）。
AI 失败自动回退到启发式规则，不阻断流程。

风格：从 presets/styles.json 读取 8 种风格，AI 必须从中选一个，超出则兜底默认。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

import requests

from modules import ark_chat
from modules.meme_single import build_meme_prompt

# —— 环境变量（从 .env 读，禁止硬编码）——
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")
ARK_EP_VISION = os.getenv("ARK_EP_VISION")

# —— 常量 ——
BASE_DIR = Path(__file__).parent.parent
DB_DIR = BASE_DIR / "data"
DB_PATH = DB_DIR / "meme_db.json"
LAST_REFRESH_PATH = DB_DIR / "last_refresh.txt"  # "YYYY-MM-DD"，每日刷新标记
STYLES_PATH = BASE_DIR / "presets" / "styles.json"

with open(STYLES_PATH, encoding="utf-8") as _f:
    AVAILABLE_STYLES = list(json.load(_f).keys())  # ["日系动漫", "吉卜力手绘", ...]
DEFAULT_STYLE = AVAILABLE_STYLES[0] if AVAILABLE_STYLES else "写实动漫风"

# —— 热榜源 ——
SOURCES = [
    {
        "name": "B站热榜",
        "url": "https://api.bilibili.com/x/web-interface/ranking/v2?rid=0&type=all",
        "headers": {"User-Agent": "Mozilla/5.0"},
        "max": 10,
    },
    {
        "name": "抖音热榜",
        "url": "https://www.douyin.com/aweme/v1/web/hot/search/list/?device_platform=webapp&aid=6383",
        "headers": {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
                    "Referer": "https://www.douyin.com/"},
        "max": 10,
    },
    {
        "name": "百度热搜",
        "url": "https://top.baidu.com/api/board?platform=wise&tab=realtime",
        "headers": {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)"},
        "max": 10,
    },
]

REQUEST_TIMEOUT = 10


# ============================================================
# 抓取
# ============================================================

def _fetch_source(source: dict) -> list[dict]:
    """抓单源，任何异常吞掉返回 []。"""
    try:
        resp = requests.get(source["url"], headers=source["headers"], timeout=REQUEST_TIMEOUT)
    except Exception:
        return []
    if resp.status_code != 200:
        return []
    try:
        data = resp.json()
    except Exception:
        return []

    name = source["name"]
    if name == "B站热榜":
        items = data.get("data", {}).get("list", [])
        out = []
        for it in items[: source["max"]]:
            stat = it.get("stat", {}) or {}
            out.append({
                "title": it.get("title", "").strip(),
                "tname": it.get("tname", "").strip(),
                "owner": (it.get("owner", {}) or {}).get("name", "").strip(),
                "view": stat.get("view", 0),
                "source": name,
                # 事件调研层需要的封面 / 简介 / BVID
                "pic": it.get("pic", "") or "",   # 封面 URL（i0.hdslb.com）
                "desc": it.get("desc", "") or "",   # 视频简介
                "bvid": it.get("bvid", "") or "",   # B 站视频 ID
            })
        return out
    elif name == "抖音热榜":
        word_list = data.get("data", {}).get("word_list", [])
        out = []
        for w in word_list[: source["max"]]:
            title = w.get("word", "")
            if not title:
                continue
            out.append({
                "title": str(title).strip(),
                "hot_value": w.get("hot_value", 0),
                "position": w.get("position", 0),
                "is_n1": w.get("is_n1", False),
                "source": name,
                "pic": "",   # 抖音热榜接口无封面
                "desc": "",
                "bvid": "",
            })
        return out
    elif name == "百度热搜":
        cards = data.get("data", {}).get("cards", [])
        out = []
        for card in cards:
            inner = card.get("content", [])
            if not inner:
                continue
            real = inner[0].get("content", [])
            for item in real[: source["max"]]:
                word = item.get("word", "") or item.get("query", "")
                if not word:
                    continue
                out.append({
                    "title": str(word).strip(),
                    "isTop": item.get("isTop", False),
                    "desc": item.get("desc", "").strip(),
                    "source": name,
                    "pic": "",    # 百度热搜无封面
                    "bvid": "",
                })
        return out
    return []


def fetch_hotspots(max_per_source: int = 10) -> list[dict]:
    """抓全部可用源，合并返回。"""
    all_items = []
    for src in SOURCES:
        if src["max"] != max_per_source:
            src = {**src, "max": max_per_source}
        items = _fetch_source(src)
        all_items.extend(items)
    return all_items


# ============================================================
# 每日刷新状态文件
# ============================================================

def _ensure_db() -> None:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists():
        DB_PATH.write_text("[]", encoding="utf-8")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _load_last_refresh_date() -> str | None:
    """返回最近一次成功刷新日期 YYYY-MM-DD，无记录则 None。"""
    try:
        v = LAST_REFRESH_PATH.read_text(encoding="utf-8").strip()
        return v or None
    except Exception:
        return None


def _save_last_refresh_date() -> None:
    LAST_REFRESH_PATH.write_text(_today_str(), encoding="utf-8")


def needs_daily_refresh() -> bool:
    """今天是否需要做一次后台静默刷新。"""
    return _load_last_refresh_date() != _today_str()


# ============================================================
# 启发式规则（AI 失败时兜底）
# ============================================================

_ROLE_HINTS = {
    "电竞": "职业选手（卡通化）", "S赛": "LOL 选手", "LOL": "LOL 选手",
    "夺冠": "冠军选手", "颁奖": "获奖选手", "明星": "明星本人（卡通化）",
    "演唱会": "歌手", "春晚": "春晚演员", "高考": "高考生",
    "结婚": "新人夫妻", "离婚": "前夫妻", "地震": "消防员",
    "救援": "救援队", "电影": "电影主角（卡通化）", "动漫": "动漫主角",
}
_SCENE_HINTS = {
    "电竞": "电竞馆舞台或直播间", "S赛": "全球总决赛舞台",
    "夺冠": "赛场中央全场欢呼", "颁奖": "颁奖台聚光灯下",
    "春晚": "央视春晚舞台", "高考": "考场教室外", "电影": "电影院或片场",
    "演唱会": "演唱会现场灯光璀璨", "地震": "废墟中的救援现场",
}


def _rule_deepen(title: str, source: str) -> dict:
    """用规则推断 role/scene/elements/style/mood 等字段。"""
    role, scene = "主角", "当代城市背景"
    for kw, r in _ROLE_HINTS.items():
        if kw in title:
            role = r
            break
    for kw, s in _SCENE_HINTS.items():
        if kw in title:
            scene = s
            break

    elements: list[dict] = []
    if source == "B站热榜":
        elements.append({"name": "热榜🏆标识", "meaning": "热榜第一醒目展示", "position": "右上角"})
        elements.append({"name": "UP主彩蛋", "meaning": "与原视频相关的梗元素", "position": "背景"})
    elif source == "抖音热榜":
        elements.append({"name": "抖音logo水印", "meaning": "来源标识", "position": "右下角"})
        elements.append({"name": "话题tag", "meaning": f"#{title[:10]}#", "position": "画面底部"})
    elif source == "百度热搜":
        elements.append({"name": "🔥热搜标识", "meaning": "置顶热榜的火焰图标", "position": "左上角"})
    elements.append({"name": f"「{title[:8]}」彩蛋", "meaning": "让观众一眼认出的关键细节", "position": "画面中心或显著位置"})

    return {
        "role": role, "scene": scene, "elements": elements,
        "meme_point": f"热榜事件「{title[:20]}」的戏谑化演绎",
        "mood": "轻松搞笑", "composition": "中景，主体突出，周围梗元素丰富",
        "lighting": "明亮高饱和", "style": DEFAULT_STYLE,
    }


# ============================================================
# AI 深化（方舟 chat/completions）
# ============================================================

_AI_SYSTEM_PROMPT = (
    "你是一名资深梗图创意总监。给你一个实时热榜事件，你要输出一份可直接用于 AI 生图的结构化方案。\n\n"
    "⚠️ 合规红线（务必遵守）：\n"
    "- 禁止指向真实可识别自然人（用卡通化/虚构/拟人形象替代）\n"
    "- 禁止涉政敏感、暴力血腥、低俗色情、宗教歧视内容\n"
    "- 提示词里应包含「AI 生成」或「仅供娱乐」字样的画面暗示\n"
    "- 热点事件可以戏谑化但不得丑化/诽谤\n\n"
    "风格必须从以下清单中选一个（超出则回退默认）：" + " / ".join(AVAILABLE_STYLES) + "\n\n"
    "只输出一个 JSON 对象，不要 markdown 代码块，不要解释。JSON 结构：\n"
    "{\n"
    '  "role":         "主角形象描述（含表情/动作，禁止只写主角）",\n'
    '  "scene":        "与事件强相关的具体场景（禁止只写当代城市背景）",\n'
    '  "elements":     [{"name":"元素名","meaning":"梗的含义","position":"位置"}], 至少 3 个，必须有 1 个与事件直接关联的彩蛋,\n'
    '  "meme_point":   "梗的笑点/核心看点一句话",\n'
    '  "mood":         "情绪氛围（搞笑/温馨/燃/治愈/讽刺）",\n'
    '  "composition":  "构图（中景/特写/俯视/广角）",\n'
    '  "lighting":     "光线（高饱和/暖色/冷色/霓虹）",\n'
    '  "style":        "从清单中选的风格名"\n'
    "}\n"
)


def _call_ark_chat_local(user_text: str, timeout: int = 30) -> str | None:
    """薄封装 → 统一走 ark_chat 模块。"""
    return ark_chat.call_ark_chat(_AI_SYSTEM_PROMPT, user_text, timeout=timeout)


def _validate_and_normalize(parsed: dict, title: str) -> dict:
    fields = ["role", "scene", "elements", "meme_point", "mood", "composition", "lighting", "style"]
    fallback = _rule_deepen(title, "")
    merged = fallback.copy()

    for f in fields:
        if f in parsed and parsed[f] is not None:
            merged[f] = parsed[f]

    if merged["style"] not in AVAILABLE_STYLES:
        merged["style"] = DEFAULT_STYLE
    if not isinstance(merged["role"], str) or len(merged["role"]) <= 2:
        merged["role"] = fallback["role"]
    if not isinstance(merged["scene"], str) or len(merged["scene"]) <= 4:
        merged["scene"] = fallback["scene"]

    elems = merged["elements"]
    if not isinstance(elems, list) or len(elems) < 3:
        merged["elements"] = fallback["elements"]
    else:
        normalized_elems = []
        for e in elems:
            if isinstance(e, str):
                normalized_elems.append({"name": e, "meaning": "", "position": ""})
            elif isinstance(e, dict):
                normalized_elems.append({
                    "name": str(e.get("name", "")),
                    "meaning": str(e.get("meaning", "")),
                    "position": str(e.get("position", "")),
                })
        has_event_easter = any(title[:4] in (e.get("name", "") + e.get("meaning", "")) for e in normalized_elems)
        if not has_event_easter:
            normalized_elems.append({
                "name": f"「{title[:8]}」彩蛋", "meaning": "观众一眼认出的关键细节", "position": "画面显著位置",
            })
        merged["elements"] = normalized_elems
    return merged


def ai_deepen_one(
    title: str,
    source: str,
    cover_url: str = "",
    desc: str = "",
    user_text: str = "",
    user_pil=None,
    brief: dict | None = None,
) -> tuple[dict, str, dict | None]:
    """对单条热点做 AI 深化。先调研（拿 brief）→ 再基于 brief 出方案。

    返回 (plan_dict, deepened_by, research_brief)。
    - plan_dict: 创作方案（含 role/scene/elements/style 等）
    - deepened_by: "ai" / "rule"
    - research_brief: 调研档案（用于落库 + UI 展示）；调研也失败则为 None

    兼容旧调用签名（只传 title/source）：cover_url/desc 为空时，会走文本归纳；
    调 app.py 里的旧调用点不用改。
    """
    from modules import event_research

    # 1. 调研（若调用方没传 brief，自动做）
    if brief is None:
        brief = event_research.research_event(
            title=title,
            source=source,
            cover_url=cover_url or "",
            desc=desc or "",
            user_text=user_text or "",
            user_pil=user_pil,
        )
    else:
        brief = dict(brief)

    # 2. 基于 brief 出方案
    brief_summary = brief.get("summary", "")
    brief_subjects = brief.get("subjects", [])
    brief_meme_points = brief.get("meme_points", [])
    brief_visuals = brief.get("visual_elements", [])
    brief_facts = brief.get("facts_from_cover", [])
    brief_conf = brief.get("confidence", "low")

    user_lines = [
        f"热榜来源：{source}",
        f"热榜事件标题：{title}",
        f"调研置信度：{brief_conf}",
        "",
        "【已知事实（必须优先使用）】",
    ]
    if brief_facts:
        user_lines.append(f"封面图事实：{'；'.join(brief_facts)}")
    if brief_summary:
        user_lines.append(f"事件总结：{brief_summary}")
    if brief_subjects:
        user_lines.append(f"关键主体：{'；'.join(brief_subjects)}")
    if brief_visuals:
        visual_desc = []
        for ve in brief_visuals:
            if isinstance(ve, dict):
                visual_desc.append(f"{ve.get('name')}（来源:{ve.get('source','?')}，{ve.get('detail','')}）")
            else:
                visual_desc.append(str(ve))
        user_lines.append(f"视觉元素（来源标注！cover=事实，inference=推断）：{'；'.join(visual_desc)}")
    if brief_meme_points:
        user_lines.append(f"梗点方向：{'；'.join(brief_meme_points)}")
    if user_text.strip():
        user_lines.append(f"【用户补充事实（最高优先级）】{user_text.strip()}")
    user_lines += [
        "",
        "请为这个热点事件设计一张梗图的完整创作方案。",
        "硬性约束：方案中的 role / scene / elements 必须能从上面的已知事实里找到依据，",
        "优先使用 cover / user 来源的事实，inference 来源仅作参考。",
        "禁止编造泛化元素如「热榜标识」「UP主彩蛋」这类无法溯源的内容。",
        "风格必须从系统预设清单选一个（输出 style 字段）。",
    ]

    raw = _call_ark_chat_local("\n".join(user_lines))
    if raw is None:
        # AI 失败 → 规则兜底：基于 brief 而不是裸标题
        plan = _rule_deepen_from_brief(title, source, brief)
        return plan, "rule", brief
    parsed = ark_chat.extract_json(raw)
    if parsed is None:
        plan = _rule_deepen_from_brief(title, source, brief)
        return plan, "rule", brief
    plan = _validate_and_normalize(parsed, title)
    return plan, "ai", brief


def _rule_deepen_from_brief(title: str, source: str, brief: dict) -> dict:
    """AI 失败时基于 brief 做规则兜底（不再用泛化的「热榜标识」）。"""
    summary = brief.get("summary", "")
    subjects = brief.get("subjects", [])
    visuals = brief.get("visual_elements", [])
    meme_points = brief.get("meme_points", [])

    role = subjects[0] if subjects else "热点主角（需卡通化）"
    scene = summary[:40] if summary else f"{source}热榜场景"

    elements: list[dict] = []
    for ve in visuals[:5]:
        if isinstance(ve, dict):
            elements.append({
                "name": ve.get("name", ""),
                "meaning": ve.get("detail", "")[:30] if ve.get("detail") else ve.get("source", ""),
                "position": "画面中",
            })
    for mp in meme_points[:2]:
        if mp and not any(str(e.get("meaning", "")) == str(mp) for e in elements):
            elements.append({"name": str(mp)[:12], "meaning": "热点梗点", "position": "画面角落"})
    if not elements:
        elements.append({"name": f"「{title[:8]}」彩蛋", "meaning": "事件关键彩蛋", "position": "画面显著位置"})

    style = DEFAULT_STYLE
    merged = {
        "role": role,
        "scene": scene,
        "elements": elements,
        "style": style,
        "meme_point": meme_points[0] if meme_points else f"「{title[:15]}」热点",
        "mood": "热点梗图氛围",
        "composition": "居中主体构图",
        "lighting": "清晰明亮",
    }
    return merged


# ============================================================
# 方案生成 + JSON 落库
# ============================================================

def _scheme_id(title: str, source: str) -> str:
    """Bug 4 修复：基于「完整 title + source」哈希（不截断），避免同源不同标题碰撞。"""
    raw = f"{title}|{source}"  # 完整 title，不截断
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def _make_keyword(title: str) -> str:
    import re as _re
    clean = _re.sub(r"[^\w\u4e00-\u9fff]", "", title)
    return clean[:12] or title[:8]


def build_schemas(hotspots: list[dict], ai_deepen: bool = False) -> tuple[list[dict], dict]:
    """把热榜条目转成创作方案列表。"""
    schemes = []
    ts = datetime.now().isoformat(timespec="seconds")
    ai_count, rule_count = 0, 0

    for h in hotspots:
        title = h.get("title", "")
        if not title:
            continue

        if ai_deepen:
            try:
                deep, method, brief = ai_deepen_one(
                    title=title,
                    source=h.get("source", ""),
                    cover_url=h.get("pic", "") or "",
                    desc=h.get("desc", "") or "",
                )
            except TypeError:
                # 旧签名兼容（极稳妥兜底）
                deep, method = ai_deepen_one(title, h.get("source", ""))
                brief = None
            if method == "ai":
                ai_count += 1
            else:
                rule_count += 1
        else:
            deep = _rule_deepen(title, h.get("source", ""))
            method = "rule"
            brief = None
            rule_count += 1

        elements_flat = [e["name"] for e in deep.get("elements", [])]
        prompt = build_meme_prompt(
            role=deep.get("role", ""),
            scene=deep.get("scene", ""),
            elements="\n".join(elements_flat),
            style=deep.get("style", DEFAULT_STYLE),
            title="",
            extra=f"热榜事件：{title}｜梗点：{deep.get('meme_point', '')}｜情绪：{deep.get('mood', '')}｜构图：{deep.get('composition', '')}｜光线：{deep.get('lighting', '')}",
        )

        scheme_id = _scheme_id(title, h.get("source", ""))

        # 调研字段（brief 由 ai_deepen_one 返回，或手动补一个无调研 brief）
        if brief is None:
            # 纯规则路径 → 轻量调研
            try:
                from modules import event_research
                brief = event_research.research_event(
                    title=title, source=h.get("source", ""),
                    cover_url=h.get("pic", "") or "",
                    desc=h.get("desc", "") or "",
                )
            except Exception:
                brief = None

        research_brief_value = brief if brief else None
        research_conf = (brief or {}).get("confidence", "low") if brief else None
        cover_url_value = h.get("pic", "") or ""

        schemes.append({
            "id": scheme_id,
            "event": title,
            "role": deep["role"],
            "scene": deep["scene"],
            "elements": deep["elements"],
            "style": deep["style"],
            "meme_point": deep.get("meme_point", ""),
            "mood": deep.get("mood", ""),
            "composition": deep.get("composition", ""),
            "lighting": deep.get("lighting", ""),
            "prompt": prompt,
            "source": h.get("source", ""),
            "keyword": _make_keyword(title),
            "hot_value": h.get("hot_value") or h.get("view") or 0,
            "generated": False,
            "deepened_by": method,
            # 事件调研层字段
            "research_brief": research_brief_value,
            "research_confidence": research_conf,
            "cover_url": cover_url_value,
            "created_at": ts,
            "updated_at": ts,
        })

    return schemes, {"ai_count": ai_count, "rule_count": rule_count}


def load_db() -> list[dict]:
    _ensure_db()
    try:
        return json.loads(DB_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_db(schemes: list[dict]) -> None:
    _ensure_db()
    DB_PATH.write_text(json.dumps(schemes, ensure_ascii=False, indent=2), encoding="utf-8")


def update_scheme(scheme_id: str, fields: dict) -> bool:
    """Bug 1 核心修复：load 一次 → 在返回的同一个列表里修改 → _save_db。

    禁止「保存前重新 load」，防止把其他进程刚写的覆盖掉。
    """
    schemes = load_db()  # 只读一次
    found = False
    for s in schemes:
        if s.get("id") == scheme_id:
            # 只覆盖传入的字段，不碰其他字段（尤其是 generated / created_at）
            for k, v in fields.items():
                s[k] = v
            s["updated_at"] = datetime.now().isoformat(timespec="seconds")
            found = True
            break
    if found:
        _save_db(schemes)
    return found


def fetch_and_update(max_per_source: int = 10, ai_deepen: bool = False) -> dict:
    """完整流程：抓热榜 → 深化（AI 或规则）→ 去重落库。"""
    hotspots = fetch_hotspots(max_per_source=max_per_source)
    if not hotspots:
        return {"fetched": 0, "new": 0, "updated": 0, "total": len(load_db()),
                "sources_ok": [], "sources_fail": [s["name"] for s in SOURCES],
                "ai_count": 0, "rule_count": 0, "ai_enabled": ai_deepen}

    new_schemes, deep_stats = build_schemas(hotspots, ai_deepen=ai_deepen)
    existing = load_db()

    existing_map = {s["id"]: s for s in existing}
    added, updated = 0, 0
    now = datetime.now().isoformat(timespec="seconds")

    for ns in new_schemes:
        sid = ns["id"]
        if sid in existing_map:
            old = existing_map[sid]
            ns["generated"] = old.get("generated", False)
            ns["created_at"] = old.get("created_at", ns["created_at"])
            ns["updated_at"] = now
            existing_map[sid] = ns
            updated += 1
        else:
            existing_map[sid] = ns
            added += 1

    final = sorted(existing_map.values(),
                   key=lambda s: (s.get("source", ""), -(s.get("hot_value", 0) or 0)))
    _save_db(final)
    _save_last_refresh_date()  # 标记今天已刷新 ✅

    sources_ok = set(h.get("source") for h in hotspots)
    sources_fail = [s["name"] for s in SOURCES if s["name"] not in sources_ok]

    return {
        "fetched": len(hotspots), "new": added, "updated": updated, "total": len(final),
        "sources_ok": list(sources_ok), "sources_fail": sources_fail,
        "ai_count": deep_stats["ai_count"], "rule_count": deep_stats["rule_count"],
        "ai_enabled": ai_deepen,
    }


def mark_generated(scheme_id: str, generated: bool = True) -> None:
    update_scheme(scheme_id, {"generated": generated})


def get_available_styles() -> list[str]:
    """读取 presets/styles.json 的风格名列表。"""
    return AVAILABLE_STYLES


# ============================================================
# Bug 3 修复：梗元素格式化（名称（含义）@位置）
# ============================================================

def format_elements(elements: list[Any]) -> str:
    """把 list[dict] 格式化成可读的多行文本。"""
    lines = []
    for e in elements:
        if isinstance(e, dict):
            name = e.get("name", "").strip()
            meaning = e.get("meaning", "").strip()
            pos = e.get("position", "").strip()
            parts = [name]
            if meaning:
                parts.append(f"（{meaning}）")
            if pos:
                parts.append(f"@{pos}")
            line = "".join(parts)
            if line.strip(" @（）"):
                lines.append(f"  - {line}")
        elif isinstance(e, str) and e.strip():
            lines.append(f"  - {e.strip()}")
    return "\n".join(lines) if lines else "  （无）"
