"""事件调研层：抓热点标题 → 多来源理解 → research_brief。

统一中间产物 research_brief 供 trending.ai_deepen_one 消费；
任何来源失败静默降级，不抛异常给 UI；零真实调用时可全 mock。
"""

from __future__ import annotations

import io
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from modules import ark_chat

BASE_DIR = Path(__file__).parent.parent


# ============================================================
# 封面下载与多模态理解
# ============================================================

def download_cover(url: str, timeout: int = 10) -> Image.Image | None:
    """下载封面 URL → PIL.Image。任何异常返回 None。"""
    if not url or not url.strip():
        return None
    try:
        resp = requests.get(url, timeout=timeout, headers={
            "User-Agent": "Mozilla/5.0",
        })
        if resp.status_code != 200:
            return None
        with Image.open(io.BytesIO(resp.content)) as im:
            return im.copy()
    except Exception:
        return None


_UNDERSTAND_COVER_SYSTEM = """你是资深热点事件视觉理解专家。任务：只根据封面图 + 简介文字，客观描述图中真实可见的内容。

硬性约束：
- 只描述图中真实存在的内容，禁止编造、禁止联想、禁止臆测图外信息
- 看不到的就留空，不要用 "可能是"、"看起来像"
- 返回 JSON（不要 Markdown 代码块、不要解释）：

{
  "facts_from_cover": ["图中确实可见的内容（2-6 条，简洁短语）"],
  "visual_elements": [
    {"name": "元素名", "detail": "视觉细节描述", "source": "cover"}
  ],
  "subjects": ["图中关键主体（人物/队伍/角色/物品）"]
}
"""


def understand_cover(pil_image: Image.Image | None, title: str = "", desc: str = "") -> dict:
    """多模态理解封面。AI 返回空/坏 JSON 时返回空结构（不抛异常）。"""
    empty: dict[str, Any] = {
        "facts_from_cover": [],
        "visual_elements": [],
        "subjects": [],
    }
    if pil_image is None:
        return empty
    try:
        from modules.style_lab import _pil_to_data_url  # 复用已有
        data_url = _pil_to_data_url(pil_image)
    except Exception:
        return empty

    user_lines = [f"【热榜标题】{title}"]
    if desc and desc.strip():
        user_lines.append(f"【视频简介】{desc.strip()}")
    user_lines.append("【封面图】请只描述图中真实存在的内容。")

    raw = ark_chat.call_ark_chat(
        system_prompt=_UNDERSTAND_COVER_SYSTEM,
        user_prompt="\n".join(user_lines),
        extra_user_content=[{"type": "image_url", "image_url": {"url": data_url}}],
        timeout=30,
    )
    if not raw or not raw.strip():
        return empty
    parsed = ark_chat.extract_json(raw)
    if not isinstance(parsed, dict):
        return empty

    out = {
        "facts_from_cover": [str(x).strip() for x in (parsed.get("facts_from_cover") or []) if str(x).strip()],
        "visual_elements": [],
        "subjects": [str(x).strip() for x in (parsed.get("subjects") or []) if str(x).strip()],
    }
    for ve in parsed.get("visual_elements") or []:
        if isinstance(ve, dict):
            name = str(ve.get("name", "")).strip()
            if not name:
                continue
            out["visual_elements"].append({
                "name": name,
                "detail": str(ve.get("detail", "")).strip(),
                "source": "cover",  # 固定，禁止 AI 改
            })
    return out


# ============================================================
# 文本归纳（无封面源）
# ============================================================

_INFER_FROM_TEXT_SYSTEM = """你是资深热点事件分析师。只有热榜标题（和可选用户补充），请客观归纳事件。

约束：
- 所有内容都是"基于标题的推断"，不是事实
- 返回 JSON（不要 Markdown 代码块）：

{
  "summary": "事件经过 2-3 句（基于标题推断，需标注不确定性）",
  "subjects": ["可能涉及的主体"],
  "meme_points": ["可能的梗点 / 调侃方向"],
  "visual_elements": [
    {"name": "元素名", "detail": "视觉想象", "source": "inference"}
  ]
}
"""


def infer_from_text(title: str, source: str, user_hint: str = "") -> dict:
    """纯文本归纳（用于抖音 / 百度无封面源）。visual_elements 必须标 inference。"""
    empty: dict[str, Any] = {
        "summary": f"（基于热榜标题「{title}」推断，{source} 无封面）",
        "subjects": [], "meme_points": [], "visual_elements": [],
    }
    user_lines = [f"【热榜来源】{source}", f"【热榜标题】{title}"]
    if user_hint.strip():
        user_lines.append(f"【用户补充】{user_hint.strip()}")
    user_lines.append("请基于标题推断事件内容，所有 visual_elements 的 source 必须是 inference。")

    raw = ark_chat.call_ark_chat(
        system_prompt=_INFER_FROM_TEXT_SYSTEM,
        user_prompt="\n".join(user_lines),
        timeout=30,
    )
    if not raw:
        return empty
    parsed = ark_chat.extract_json(raw)
    if not isinstance(parsed, dict):
        return empty

    visual = []
    for ve in parsed.get("visual_elements") or []:
        if isinstance(ve, dict):
            name = str(ve.get("name", "")).strip()
            if name:
                visual.append({"name": name, "detail": str(ve.get("detail", "")).strip(), "source": "inference"})

    return {
        "summary": str(parsed.get("summary", "")).strip() or empty["summary"],
        "subjects": [str(x).strip() for x in (parsed.get("subjects") or []) if str(x).strip()],
        "meme_points": [str(x).strip() for x in (parsed.get("meme_points") or []) if str(x).strip()],
        "visual_elements": visual,
    }


# ============================================================
# 用户喂料
# ============================================================

def merge_user_input(
    brief: dict,
    user_text: str = "",
    user_pil: Image.Image | None = None,
) -> dict:
    """用户输入并入 brief。用户事实优先级高于模型推断。"""
    brief = dict(brief)  # 浅拷贝，不污染入参
    if not brief:
        brief = _empty_brief()

    if user_text and user_text.strip():
        # 用户文字 → 合并进 summary（高置信） + meme_points
        brief["summary"] = f"{brief.get('summary', '')}\n【用户补充】{user_text.strip()}".strip()
        brief.setdefault("meme_points", [])
        brief["meme_points"].append(f"[用户] {user_text.strip()[:80]}")
        brief.setdefault("sources", [])
        brief["sources"].append("user:text")

    if user_pil is not None:
        cover_res = understand_cover(user_pil, title="[用户截图]")
        brief["facts_from_cover"] = list(set(brief.get("facts_from_cover", []) + cover_res["facts_from_cover"]))
        brief["subjects"] = list(set(brief.get("subjects", []) + cover_res["subjects"]))
        # visual_elements 的 source 改 user（用户截图是用户主动提供的事实）
        for ve in cover_res["visual_elements"]:
            ve = dict(ve); ve["source"] = "user"
            brief.setdefault("visual_elements", []).append(ve)
        brief.setdefault("sources", [])
        brief["sources"].append("user:image")

    # 用户输入 → 置信度至少 medium（如果之前是 low）
    cur = brief.get("confidence", "low")
    if cur == "low" and (user_text or user_pil is not None):
        brief["confidence"] = "medium"
    return brief


# ============================================================
# 可选联网（默认关闭）
# ============================================================

def web_search_enabled() -> bool:
    """读环境变量 ENABLE_WEB_SEARCH，默认 false / 未设置即关闭。"""
    v = (os.environ.get("ENABLE_WEB_SEARCH") or "").strip().lower()
    return v in ("1", "true", "yes", "on")


# ============================================================
# 总入口
# ============================================================

def _empty_brief() -> dict:
    return {
        "summary": "",
        "subjects": [],
        "meme_points": [],
        "visual_elements": [],
        "facts_from_cover": [],
        "inferences": [],
        "sources": [],
        "confidence": "low",
        "researched_at": "",
    }


def _compute_confidence(brief: dict, cover_ok: bool, text_ok: bool) -> str:
    sources = brief.get("sources", [])
    has_user = any(s.startswith("user:") for s in sources)
    # 有封面 → high
    if cover_ok:
        return "high"
    # 无封面 + 用户喂料 → medium
    if has_user:
        return "medium"
    # 纯文本归纳（抖音/百度/封面下载失败）→ 一律 low
    return "low"


def research_event(
    title: str,
    source: str,
    cover_url: str = "",
    desc: str = "",
    user_text: str = "",
    user_pil: Image.Image | None = None,
) -> dict:
    """统一入口：按来源汇聚 → 归一化 → 计算置信度。

    任何来源失败静默降级；全部失败返回 confidence=low 空 brief，不抛异常。
    """
    brief = _empty_brief()
    brief["researched_at"] = datetime.now().isoformat(timespec="seconds")
    brief["sources"].append(f"source:{source}")

    cover_ok = False
    text_ok = False

    # 1. 有封面 → 下载 + 多模态理解
    cover_pil = download_cover(cover_url) if cover_url else None
    if cover_pil is not None:
        try:
            cov = understand_cover(cover_pil, title, desc)
            brief["facts_from_cover"] = cov["facts_from_cover"]
            brief["visual_elements"] = cov["visual_elements"]
            brief["subjects"] = cov["subjects"]
            cover_ok = True
            brief["sources"].append(f"cover:{cover_url[:60]}")
            # summary 给一句基础描述
            if desc and desc.strip():
                brief["summary"] = desc.strip()[:200]
        except Exception:
            cover_ok = False

    # 2. 无封面（封面源下载失败也算无）→ 文本归纳
    if not cover_ok:
        try:
            inf = infer_from_text(title, source)
            brief["summary"] = inf["summary"]
            brief["subjects"] = inf["subjects"]
            brief["meme_points"] = inf["meme_points"]
            brief["visual_elements"] = inf["visual_elements"]
            brief["inferences"] = inf["visual_elements"]  # 把 inference 也记入 inferences 字段
            text_ok = True
            brief["sources"].append("text_inference")
        except Exception:
            text_ok = False

    # 3. 合并用户喂料
    if user_text or user_pil is not None:
        brief = merge_user_input(brief, user_text, user_pil)

    # 4. 可选联网（本版本默认关闭，实现留 stub）
    if web_search_enabled():
        # TODO: 豆包搜索 integration（需用户确认开通）
        pass

    brief["confidence"] = _compute_confidence(brief, cover_ok, text_ok)

    # 归一化：确保所有数组字段存在
    for key in ("subjects", "meme_points", "visual_elements",
                "facts_from_cover", "inferences", "sources"):
        if not isinstance(brief.get(key), list):
            brief[key] = []
    return brief
