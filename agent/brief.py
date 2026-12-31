"""规则式意图解析：把一句人话变成校验过的 Brief。

边界：
- 不调用任何模型，纯关键词规则，离线可测；
- 只读风格库（list_styles / get_style），不写入、不生成图片；
- 热点只记录关键词，不联网抓取。
"""

from __future__ import annotations

import re
from pathlib import Path

from agent.contracts import SCENARIOS, Brief
from modules import style_lab

BASE_DIR = Path(__file__).resolve().parent.parent


class BriefError(ValueError):
    """意图解析/校验失败，消息为中文人话。"""


# 场景判定规则，按顺序命中，先命中先定
SCENARIO_RULES = (
    ("color", ("调色", "调一下色", "亮度", "对比度", "饱和度", "冷暖")),
    ("meme", ("梗图", "表情包", "meme")),
    ("compose", ("合成", "拼在一起", "多元素", "组合", "拼图")),
    ("element", ("元素", "单个元素", "只改这个元素")),
    # 106 号：从零画/做一张图（没有原图也能创作）；放在最后，写了「梗图」仍然走 meme
    (
        "create",
        (
            "画一张", "画张", "画个", "帮我画", "做一张", "做张", "做一张图",
            "生成一张", "创作一张", "原创", "宣传图", "海报", "壁纸", "封面",
        ),
    ),
)

# 硬要求识别：值 → 触发词，顺序即输出顺序
HARD_REQUIREMENT_RULES = (
    (
        "no_face_change",
        ("别改脸", "不要改脸", "保持长相", "脸别变", "像本人", "保脸", "不要换脸"),
    ),
    ("no_text", ("别加字", "不要文字", "别写字", "无文字", "不要加字", "别带字")),
    ("keep_composition", ("保持构图", "构图别变", "位置别动", "构图不变")),
    ("no_extra_limbs", ("别多手", "不要多手", "手脚别崩", "别多脚")),
)
HARD_REQUIREMENT_VALUES = tuple(item[0] for item in HARD_REQUIREMENT_RULES)

# 场景 → (最少输入张数, 最多输入张数)
INPUT_COUNTS = {
    "style": (1, 1),
    "element": (1, 1),
    "color": (1, 1),
    "compose": (1, 3),
    # 106 号：梗图 / 自由创作允许 0 张参考图（纯文字出图）
    "meme": (0, 2),
    "create": (0, 3),
}

BUDGET_MESSAGE = "预算超出单次上限：最多 4 张 / ¥2.00 / 600 秒"

# 107 号：后期叠字幕的样式（对应 modules/caption.py 的 style）
CAPTION_STYLES = ("subtitle", "bar", "poster", "bubble", "free")

# 108 号：组图张数区间（与单次 max_images ≤ 4 对齐）
SHOT_LIMITS = (2, 4)


def normalize_shots(shots) -> list[dict]:
    """组图分镜归一：只留 dict、字段裁剪；visual 为空直接报错（第几张要写清楚）。"""
    if not isinstance(shots, (list, tuple)):
        return []
    result: list[dict] = []
    for index, item in enumerate(shots, start=1):
        if not isinstance(item, dict):
            continue
        visual = str(item.get("visual") or "").strip()[:400]
        if not visual:
            raise BriefError(f"组图第 {index} 张缺少画面描述（visual）")
        caption_style = str(item.get("caption_style") or "subtitle").strip()
        result.append(
            {
                "title": str(item.get("title") or "").strip()[:12],
                "visual": visual,
                "caption": str(item.get("caption") or "").strip()[:60],
                "caption_style": caption_style if caption_style in CAPTION_STYLES else "subtitle",
                # 117 号：整组风格锁（每张同一条，用来保证一套作品的画风一致）
                "style_lock": str(item.get("style_lock") or "").strip()[:40],
                "extra": str(item.get("extra") or "").strip()[:200],
                "style": str(item.get("style") or "").strip(),
                "size": str(item.get("size") or "").strip(),
            }
        )
    return result

# 105 号：画幅 → 火山方舟官方 2K 档位尺寸（比例相同、总像素在 Seedream 允许区间内）
ASPECT_SIZES = {
    "1:1": "2048x2048", "4:3": "2304x1728", "3:4": "1728x2304",
    "16:9": "2848x1600", "9:16": "1600x2848", "3:2": "2496x1664",
    "2:3": "1664x2496", "21:9": "3136x1344",
}

# 关键词 → 画幅；顺序即优先级（「开屏」比「竖屏」更具体，先判）
ASPECT_KEYWORDS = (
    ("9:16", ("开屏",)),
    ("3:4", ("竖屏", "竖图", "竖版", "竖构图", "纵向", "手机壁纸", "手机竖屏", "抖音图文", "某音图文")),
    ("16:9", ("横屏", "横图", "横版", "横构图", "宽屏", "电脑壁纸")),
    ("1:1", ("方图", "方形", "正方形", "头像")),
)

# 数字 + 分隔符（:：xX×*/ 或「比」）+ 数字
_ASPECT_PATTERN = re.compile(r"(\d{1,2})\s*[:：xX×*/比]\s*(\d{1,2})")


def normalize_aspect(value: str) -> str:
    """把 `3：4` / `3x4` / `3×4` / `3*4` / `3/4` / `3比4` 归一成 `3:4`；不认识的返回空串。"""
    text = str(value or "").strip()
    if not text:
        return ""
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[:：xX×*/比]", ":", text)
    return text if text in ASPECT_SIZES else ""


def detect_aspect(text: str) -> str:
    """从一句话里认画幅：显式数字比例优先，其次关键词；认不出返回空串。"""
    content = str(text or "")
    for match in _ASPECT_PATTERN.finditer(content):
        key = normalize_aspect(f"{match.group(1)}:{match.group(2)}")
        if key:
            return key
    for key, words in ASPECT_KEYWORDS:
        if any(word in content for word in words):
            return key
    return ""


def resolved_size(brief: Brief, fallback: str = "2K") -> str:
    """Brief → 实际出图尺寸：有合法画幅走档位表，否则沿用 output_size。"""
    aspect = normalize_aspect(getattr(brief, "aspect", "") or "")
    if aspect:
        return ASPECT_SIZES[aspect]
    return str(brief.output_size or fallback)



def _library_style_names() -> list[str]:
    """只读风格库取全部风格名；库不可用时退回空列表。"""
    try:
        items = style_lab.list_styles()
    except Exception:
        return []
    return [str(item.get("name", "")).strip() for item in items if item.get("name")]


def detect_style(text: str, style_names: list[str] | None = None) -> str:
    """在文本里找风格名，最长匹配优先（避免「国风工笔」被「工笔」截胡）。"""
    content = text or ""
    names = list(style_names) if style_names is not None else _library_style_names()
    hits = [name for name in names if name and name in content]
    if not hits:
        return ""
    return max(hits, key=len)


def _detect_scenario(text: str) -> str:
    for scenario, keywords in SCENARIO_RULES:
        if any(keyword in text for keyword in keywords):
            return scenario
    return "style"


def _detect_hard_requirements(text: str) -> list[str]:
    found: list[str] = []
    for value, keywords in HARD_REQUIREMENT_RULES:
        if any(keyword in text for keyword in keywords):
            found.append(value)
    return found


def parse_brief(
    text: str,
    *,
    inputs: list[str] | None = None,
    style_names: list[str] | None = None,
) -> Brief:
    """把一句话解析成 Brief（只解析，不校验；校验交给 validate_brief）。"""
    raw = (text or "").strip()
    if not raw:
        raise BriefError("请先描述想做什么")

    scenario = _detect_scenario(raw)
    style = detect_style(raw, style_names)
    # 99 号：不再区分轻量/彻底（用户说「彻底」也按标准渲染档走）
    mode = "标准"
    hard_requirements = _detect_hard_requirements(raw)
    wants_text = any(word in raw for word in ("加字", "标题", "字幕")) and "no_text" not in hard_requirements

    if any(word in raw for word in ("只出一张", "一张", "一次")):
        max_images = 1
    elif any(word in raw for word in ("多试", "几张", "多出", "备选")):
        max_images = 3
    else:
        max_images = 3

    budget_cny = 0.5 if any(word in raw for word in ("省钱", "便宜", "低成本")) else 1.0
    hotspot = (
        {"enabled": True, "query": raw[:120]}
        if any(word in raw for word in ("热点", "最近", "这两天", "今天", "热搜"))
        else {}
    )

    paths = [str(item) for item in (inputs or [])]
    return Brief(
        goal=raw[:500],
        scenario=scenario,
        style=style,
        style_hint=style,
        mode=mode,
        hard_requirements=hard_requirements,
        inputs=paths,
        max_seconds=180,
        hotspot=hotspot,
        budget_cny=budget_cny,
        max_images=max_images,
        source_image=paths[0] if paths else None,
        wants_text=wants_text,
        output_size="2K",
        aspect=detect_aspect(raw),
        extra={"raw": raw, "extra_text": raw},
    )


def _ensure_style_exists(style: str) -> None:
    try:
        style_lab.get_style(style)
    except Exception:
        raise BriefError(f"风格「{style}」不存在") from None


def validate_brief(brief: Brief) -> Brief:
    """校验并补全 Brief，失败抛 BriefError；成功返回同一个对象。"""
    goal = (brief.goal or "").strip()
    if not goal:
        raise BriefError("请先描述想做什么")
    brief.goal = goal[:500]

    scenario = brief.scenario or "auto"
    if scenario == "auto":
        if brief.style:
            scenario = "style"
        else:
            raise BriefError("请说明要做什么（风格化/合成/梗图/调色）")
    if scenario not in SCENARIOS:
        raise BriefError(f"不认识的场景：{scenario}")
    brief.scenario = scenario

    if brief.mode not in ("标准", "轻量", "彻底"):
        raise BriefError(f"不认识的渲染档：{brief.mode}")
    # 99 号：取消轻量/彻底双档；旧记录/旧表单传进来的值一律归一到「标准」
    brief.mode = "标准"

    style = (brief.style or "").strip()
    if scenario == "style":
        if not style:
            raise BriefError("缺少风格：请说明想要哪种风格")
        _ensure_style_exists(style)
    elif scenario in ("compose", "element", "create") and style:
        _ensure_style_exists(style)
    brief.style = style

    requirements: list[str] = []
    for item in brief.hard_requirements or []:
        if item in HARD_REQUIREMENT_VALUES and item not in requirements:
            requirements.append(item)
    brief.hard_requirements = requirements

    resolved: list[str] = []
    for item in brief.inputs or []:
        raw_path = str(item).strip()
        if not raw_path:
            continue
        path = Path(raw_path)
        if not path.is_absolute():
            path = BASE_DIR / path
        if not path.is_file():
            raise BriefError(f"输入图不存在：{raw_path}")
        resolved.append(str(path.resolve()))

    low, high = INPUT_COUNTS.get(scenario, (1, 4))
    if not (low <= len(resolved) <= high):
        scene_name = SCENARIOS[scenario]
        if low == 0:
            raise BriefError(f"{scene_name}最多 {high} 张参考图，当前 {len(resolved)} 张")
        if low == high:
            raise BriefError(f"{scene_name}需要 {low} 张输入图，当前 {len(resolved)} 张")
        raise BriefError(f"{scene_name}需要 {low}–{high} 张输入图，当前 {len(resolved)} 张")

    if not (1 <= brief.max_images <= 4):
        raise BriefError(BUDGET_MESSAGE)
    if not (0.01 <= brief.budget_cny <= 2.0):
        raise BriefError(BUDGET_MESSAGE)
    if not (30 <= brief.max_seconds <= 600):
        raise BriefError(BUDGET_MESSAGE)

    brief.inputs = resolved
    brief.source_image = resolved[0] if resolved else None

    # 107 号：字幕（后期叠加）—— 硬要求「不加字」优先，静默清空
    brief.caption = str(getattr(brief, "caption", "") or "").strip()[:120]
    if brief.caption_style not in CAPTION_STYLES:
        brief.caption_style = "subtitle"
    if "no_text" in brief.hard_requirements:
        brief.caption = ""

    # 108 号：组图分镜规则（2–4 张，且不超过本次张数上限）
    brief.shots = normalize_shots(getattr(brief, "shots", []) or [])
    if brief.shots:
        count = len(brief.shots)
        if not (SHOT_LIMITS[0] <= count <= SHOT_LIMITS[1]):
            raise BriefError(f"组图需要 2–4 张，当前 {count} 张")
        if count > int(brief.max_images):
            raise BriefError(
                f"组图 {count} 张超过本次张数上限 {brief.max_images}（请调大 max_images）"
            )

    # 105 号：画幅归一；不认识的直接报错，别让下游拿到脏值
    raw_aspect = str(getattr(brief, "aspect", "") or "").strip()
    if not raw_aspect:
        brief.aspect = ""
    else:
        normalized = normalize_aspect(raw_aspect)
        if not normalized:
            raise BriefError(
                f"不认识的画幅：{raw_aspect}（可选：{'、'.join(ASPECT_SIZES)}）"
            )
        brief.aspect = normalized
    return brief


def brief_summary(brief: Brief) -> str:
    """一行中文摘要，给计划卡标题用。"""
    scene_name = SCENARIOS.get(brief.scenario, brief.scenario or "未指定")
    style_name = brief.style or "未指定"
    count = len(brief.inputs)
    if brief.scenario == "color":
        # 调色没有风格，也不调模型，别写“风格：未指定”
        summary = (
            f"本地调色｜{count} 张输入"
            f"｜预算 ¥{brief.budget_cny:.2f} / {brief.max_images} 张"
        )
    elif brief.scenario == "meme":
        summary = (
            f"{scene_name}｜风格：{style_name}｜参考 {count} 张"
            f"｜预算 ¥{brief.budget_cny:.2f} / {brief.max_images} 张"
        )
    elif brief.scenario == "create":
        # 106 号：自由创作可以 0 张参考图，写成「参考」而不是「输入」
        summary = (
            f"{scene_name}｜风格：{brief.style or '按描述'}｜{count} 张参考"
            f"｜预算 ¥{brief.budget_cny:.2f} / {brief.max_images} 张"
        )
    else:
        summary = (
            f"{scene_name}｜风格：{style_name}｜{count} 张输入"
            f"｜预算 ¥{brief.budget_cny:.2f} / {brief.max_images} 张"
        )
    event = str((brief.hotspot or {}).get("event") or "").strip()
    if event:
        summary += f"｜热点：{event[:20]}"
    aspect = normalize_aspect(getattr(brief, "aspect", "") or "")
    if aspect:
        summary += f"｜画幅 {aspect}"
    caption = str(getattr(brief, "caption", "") or "").strip()
    if caption:
        summary += f"｜字幕：{caption[:12]}"
    shots = getattr(brief, "shots", None) or []
    if shots:
        summary += f"｜组图 {len(shots)} 张"
    return summary
