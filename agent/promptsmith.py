"""Prompt 编译器：把一句话 brief 拆成五段，按模型已知缺陷补禁令。

边界：
- `rule_compile` 纯函数、不联网；
- 只有非 mock 且注入/可用对话模型时才调 LLM，失败一律静默回退规则编译；
- 编译失败绝不冒泡（不能因为优化 prompt 把出图搞挂）。

99 号：渲染口径改成单一「标准档」（主体保真 + 画风重译 + 背景/氛围按创意经营）；
如果 brief.extra["concept"] 带了创意概念（title / hook / visual），写进构图与 user prompt。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

_ROLE_PREFIX = re.compile(r"^主角是[「\"'（(]?")
_ROLE_BREAKS = ("，", ",", "。", "；", ";", "：", ":", "…", "\n")
_QUOTES = ("「", "」", "\"", "'", "“", "”", "‘", "’")

SECTION_TAGS = ("主体", "画风", "构图", "光线", "禁止")

SYSTEM_PROMPT = (
    "你是提示词工程师。只输出一个 JSON 对象，不要解释、不要代码块。"
    "字段固定为 subject、style_detail、composition、lighting、negative，值都是中文字符串。"
    "渲染口径是标准档：主体身份与辨识度要保住，画风要完整重译（笔触/材质/色彩/光影都要换），"
    "背景、氛围与配饰可按创意画面重新经营；negative 写不要文字水印 logo、不要多余人物、不要变形手脚。"
)

_REQUIRED_KEYS = ("subject", "style_detail", "composition", "lighting", "negative")


@dataclass(frozen=True)
class CompiledPrompt:
    subject: str
    style_detail: str
    composition: str
    lighting: str
    negative: str
    source: str          # "llm" | "rule"
    notes: str = ""

    def to_prompt(self) -> str:
        """五段拼成一段中文 prompt，段间用换行。"""
        lines = [
            f"【主体】{self.subject}",
            f"【画风】{self.style_detail}",
            f"【构图】{self.composition}",
            f"【光线】{self.lighting}",
            f"【禁止】{self.negative}",
        ]
        return "\n".join(line for line in lines if line.strip())


# ----------------------------------------------------------------------
# 规则编译
# ----------------------------------------------------------------------


def _clean_role(raw, limit: int = 24) -> str:
    """热点 role 常是整句，只取一个可读主语短语，避免套嵌。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    text = _ROLE_PREFIX.sub("", text).strip()
    for mark in _QUOTES:
        text = text.replace(mark, "")
    text = text.strip("（()） ")
    for sep in _ROLE_BREAKS:
        if sep in text:
            text = text.split(sep, 1)[0]
    return text[:limit].strip()


def _meme_role(brief) -> str:
    subject = str(getattr(brief, "subject", "") or "").strip()
    if subject:
        return _clean_role(subject)
    hotspot = getattr(brief, "hotspot", {}) or {}
    return _clean_role(hotspot.get("role") or "")


def _style_detail(style: str, style_prompt: str, scenario: str) -> str:
    base = style or ("写实动漫风" if scenario == "meme" else "按描述")
    prompt = str(style_prompt or "").strip()
    if prompt:
        return f"{base}；{prompt[:200]}"
    return base


def _concept(brief) -> dict:
    """取 brief 上挂的创意概念（没有就返回空 dict）。"""
    extra = getattr(brief, "extra", {}) or {}
    concept = extra.get("concept") if isinstance(extra, dict) else None
    if not isinstance(concept, dict):
        return {}
    return {
        "title": str(concept.get("title") or "").strip(),
        "hook": str(concept.get("hook") or "").strip(),
        "visual": str(concept.get("visual") or "").strip(),
    }


def _lore(brief) -> dict:
    """111 号：取 brief 上挂的梗要素卡（没有就返回空 dict）。"""
    extra = getattr(brief, "extra", {}) or {}
    lore = extra.get("lore") if isinstance(extra, dict) else None
    if not isinstance(lore, dict):
        return {}
    return {
        "title": str(lore.get("title") or "").strip(),
        "gist": str(lore.get("gist") or "").strip(),
        "points": [str(item).strip() for item in (lore.get("points") or []) if str(item).strip()],
        "must_include": [
            str(item).strip() for item in (lore.get("must_include") or []) if str(item).strip()
        ],
        "captions": [
            str(item).strip() for item in (lore.get("captions") or []) if str(item).strip()
        ],
    }


TONE_LINES = {
    "roast": (
        "；语气：吐槽讽刺向——必须把主体画成夸张滑稽的丑态/颜艺"
        "（崩坏鬼脸、小丑化、被反噬、社死），禁止画成帅气海报或正经大片"
    ),
    "cute": (
        "；语气：可爱反差萌——表情清爽元气、纯真笑容或好奇张望，"
        "禁止坏笑/阴笑/偷瞄/斜眼/舔舌/猥琐感"
    ),
}


def _tone_line(brief) -> str:
    """121 号：语气轨文案（roast / cute 才有，其余空串）。"""
    extra = getattr(brief, "extra", {}) or {}
    tone = str(extra.get("tone") or "").strip().lower() if isinstance(extra, dict) else ""
    return TONE_LINES.get(tone, "")


def _subject(brief, scenario: str) -> str:
    if scenario == "style":
        return "保留原图主体的身份、五官/毛色与标志性特征，姿态、朝向与位置不乱改"
    if scenario == "element":
        return "保留原有造型、配色和辨识特征，只画一个主体"
    if scenario == "meme":
        role = _meme_role(brief)
        return f"主角是{role}" if role else "主角"
    if scenario == "compose":
        return "第 1 张为主角，其余为场景/元素"
    if scenario == "create":
        return "按用户描述原创完整画面（人物/场景/道具/构图都按描述经营）"
    return "按用户描述生成画面"


def _composition(scenario: str) -> str:
    return {
        "style": "主体位置稳定；背景、环境与氛围可按画风重新经营",
        "element": "单个主体居中，干净浅色背景",
        "meme": "主体突出，允许夸张表情与动作",
        "compose": "多元素自然融合，不堆砌",
        "create": "按描述构图，主体突出",
    }.get(scenario, "按用户描述构图")


def _lighting(scenario: str) -> str:
    return {
        "style": "按画风重塑光影氛围，光线讲究、有层次",
        "element": "柔和均匀",
        "meme": "明亮",
        "compose": "与场景一致",
        "create": "按描述",
    }.get(scenario, "自然光")


def _negative(scenario: str) -> str:
    base = "不要任何文字、水印、字幕、logo；不要多余人物；不要变形的手脚"
    if scenario == "element":
        return base + "；不要背景残留"
    if scenario in ("meme", "create"):
        return base + "；不要真实品牌 logo"
    return base


def rule_compile(brief, *, extra="", style_prompt="") -> CompiledPrompt:
    """纯函数：按 brief 字段拆五段（不联网、不抛异常）。"""
    scenario = str(getattr(brief, "scenario", "") or "").strip()
    style = str(getattr(brief, "style", "") or "").strip()
    inputs = list(getattr(brief, "inputs", []) or [])
    hards = list(getattr(brief, "hard_requirements", []) or [])
    hotspot = getattr(brief, "hotspot", {}) or {}

    subject = _subject(brief, scenario)
    style_detail = _style_detail(style, style_prompt, scenario)
    composition = _composition(scenario)
    lighting = _lighting(scenario)
    negative = _negative(scenario)

    # 六条补充规则：硬要求 / 国风工笔缺陷规避 / 热点
    if "no_face_change" in hards:
        negative += "；不要改变五官"
    if "no_text" in hards:
        negative += "；不要出现文字"
    if "keep_composition" in hards:
        composition += "；保持原构图"
    if "no_extra_limbs" in hards:
        negative += "；不要多手多脚"
    if style == "国风工笔" and inputs:
        style_detail += "；工笔只用于背景与装饰，人脸保持写实"

    event = str(hotspot.get("event") or "").strip() if isinstance(hotspot, dict) else ""
    if event:
        composition += "；热点背景：" + event[:30]

    # 118 号：梗卡的「画面必须出现」排最前、全部列出，概念不能顶掉它
    lore = _lore(brief)
    if lore.get("must_include"):
        composition += "；画面必须出现（缺一不可）：" + "、".join(lore["must_include"][:6])
    if lore.get("points"):
        composition += "；梗要点：" + "；".join(lore["points"][:2])

    # 99 号：创意画面（场景/道具/表情/光线氛围）直接进构图；没有创意就什么都不加
    concept = _concept(brief)
    if concept.get("visual"):
        composition += (
            "；创意画面：" + concept["visual"] + "（不得替换或省略「画面必须出现」里的任何一项）"
        )
    # 121 号：语气轨（roast 讽刺 / cute 可爱反差），none 不加
    composition += _tone_line(brief)

    extra_text = str(extra or "").strip()
    if extra_text:
        composition += "；补充：" + extra_text[:400]

    return CompiledPrompt(
        subject=subject,
        style_detail=style_detail,
        composition=composition,
        lighting=lighting,
        negative=negative,
        source="rule",
    )


# ----------------------------------------------------------------------
# LLM 编译（失败静默回退）
# ----------------------------------------------------------------------


def _user_prompt(brief, extra: str, style_prompt: str) -> str:
    scenario = str(getattr(brief, "scenario", "") or "")
    goal = str(getattr(brief, "goal", "") or "")
    style = str(getattr(brief, "style", "") or "")
    inputs = list(getattr(brief, "inputs", []) or [])
    hards = list(getattr(brief, "hard_requirements", []) or [])
    hotspot = getattr(brief, "hotspot", {}) or {}
    event = str(hotspot.get("event") or "") if isinstance(hotspot, dict) else ""

    lines = [
        f"场景：{scenario}",
        f"用户描述：{goal}",
        f"风格：{style or '未指定'}",
        f"风格提示词：{str(style_prompt or '')[:200]}",
        f"参考图张数：{len(inputs)}",
        f"硬要求：{'、'.join(hards) if hards else '无'}",
    ]
    # 118 号：梗卡块排在最前，「画面必须出现」全列出、措辞加大
    lore = _lore(brief)
    if lore and (lore.get("title") or lore.get("points") or lore.get("must_include")):
        parts = [f"梗要素卡：《{lore['title']}》" if lore.get("title") else "梗要素卡"]
        if lore.get("gist"):
            parts[0] += f"—— {lore['gist']}"
        if lore.get("points"):
            parts.append("要点：" + "；".join(lore["points"][:2]))
        if lore.get("must_include"):
            parts.append("画面必须出现（缺一不可）：" + "、".join(lore["must_include"][:6]))
        if lore.get("captions"):
            parts.append("字幕备选：" + " / ".join(lore["captions"][:3]))
        lines.append("；".join(parts)[:400])
    concept = _concept(brief)
    if concept.get("title") or concept.get("hook") or concept.get("visual"):
        lines.append(
            f"创意概念：《{concept.get('title', '')}》—— {concept.get('hook', '')}；"
            f"画面要点：{concept.get('visual', '')}（不得替换或省略上面的必须项）"
        )
    if extra:
        lines.append(f"补充：{str(extra)[:400]}")
    # 121 号：语气轨同位置追加（none 不加）
    tone_line = _tone_line(brief)
    if tone_line:
        lines.append(tone_line.lstrip("；"))
    if event:
        lines.append(f"热点事件：{event[:30]}")
    lines.append("请只输出 JSON：subject / style_detail / composition / lighting / negative。")
    return "\n".join(lines)


def _parse_json(text: str):
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```$", "", cleaned).strip()
    try:
        data = json.loads(cleaned)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _ask_llm(run, brief, extra: str, style_prompt: str, chat_fn):
    user = _user_prompt(brief, extra, style_prompt)
    if chat_fn is not None:
        text = chat_fn(SYSTEM_PROMPT, user)
    else:
        from modules import gateway  # 延迟导入，避免与 runtime 循环

        text = gateway.chat(run, SYSTEM_PROMPT, user, task="plan.text")

    if not text:
        return None
    text = str(text).strip()
    if text.startswith("【MOCK】"):
        return None

    data = _parse_json(text)
    if data is None:
        return None

    fields = {}
    for key in _REQUIRED_KEYS:
        value = str(data.get(key) or "").strip()
        if not value:
            return None
        fields[key] = value
    return CompiledPrompt(source="llm", **fields)


def compile_prompt(run, brief, *, extra="", style_prompt="", chat_fn=None) -> CompiledPrompt:
    """先试 LLM，任何失败/异常都静默回退 rule_compile。"""
    try:
        if run is not None and getattr(run, "mock", False):
            return rule_compile(brief, extra=extra, style_prompt=style_prompt)
        compiled = _ask_llm(run, brief, extra, style_prompt, chat_fn)
        if compiled is not None:
            return compiled
    except Exception:
        # 编译失败绝不冒泡
        pass

    try:
        return rule_compile(brief, extra=extra, style_prompt=style_prompt)
    except Exception:
        return CompiledPrompt(
            subject="按用户描述生成画面",
            style_detail="按描述",
            composition="自然构图",
            lighting="自然光",
            negative="不要文字、水印",
            source="rule",
        )
