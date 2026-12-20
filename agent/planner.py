"""计划器：Brief → Plan。只排已接进执行器的能力，其余明确拒绝。

边界：
- 不调用模型、不落盘、不生成图片；
- 能力是否可用统一问 agent.capabilities，不在这里重复判断。
"""

from __future__ import annotations

import re

NEGATIONS = ("不", "别", "勿", "没", "免")

# 含“别”但不是否定，判断前先从分句里剔掉
_FALSE_FRIENDS = ("特别", "区别", "类别", "分别", "告别", "个别")

from agent import capabilities, hotspot as hotspot_mod, policy
from agent.brief import validate_brief
from agent.contracts import Brief, Plan, Step


class PlannerError(ValueError):
    """计划器异常，消息为中文人话。"""


# 场景 → 能力 id
SCENARIO_TO_FUNCTION = {
    "style": "style.transfer",
    "compose": "workshop.compose",
    "element": "style.element",
    "meme": "meme.generate",
    "color": "color.adjust",
}

# A2-1：接入工坊合成（单方案）；A2-5：接入智能调色与梗图
SUPPORTED_FUNCTIONS = {
    "style.transfer",
    "style.element",
    "workshop.compose",
    "color.adjust",
    "meme.generate",
}

IMAGE_KINDS = ("style.transfer", "style.element", "workshop.compose", "meme.generate")

COLOR_KEYS = ("temperature", "brightness", "contrast", "saturation", "sharpness", "vignette")

# 顺序有意义：先认“暗角”，避免只命中“暗”；命中后从文本里抹掉，避免一个词触发两组参数
_COLOR_RULES = (
    ("temperature", ("夕阳", "偏暖", "暖"), 25),
    ("temperature", ("蓝调", "偏冷", "冷"), -25),
    ("vignette", ("暗角", "氛围"), 30),
    ("brightness", ("提亮", "亮"), 20),
    ("brightness", ("压暗", "暗"), -20),
    ("contrast", ("通透", "对比"), 15),
    ("saturation", ("低饱和", "灰"), -20),
    ("saturation", ("高饱和", "鲜艳"), 20),
    ("sharpness", ("锐", "清晰"), 20),
)

HARD_LABELS = {
    "no_face_change": "不改脸",
    "no_text": "不加字",
    "keep_composition": "保持构图",
    "no_extra_limbs": "不出现多手多脚",
}


def color_params_from_text(text: str) -> dict:
    """把中文调色意图转成 6 个整数参数；同一参数只取第一次命中。"""
    remaining = str(text or "")
    result = {key: 0 for key in COLOR_KEYS}
    matched = False

    for key, words, value in _COLOR_RULES:
        if result[key]:
            continue
        for word in words:
            if not word or word not in remaining:
                continue
            idx = remaining.find(word)
            # 只看同一分句内的紧邻否定，避免把上一句的“不/别”算到本词头上
            clause = re.split(r"[，,。；;：:！!？?\s]", remaining[:idx])[-1]
            for friend in _FALSE_FRIENDS:
                clause = clause.replace(friend, "")
            window = clause[-4:]
            if any(neg in window for neg in NEGATIONS):
                # 否定用法：跳过本规则，抹掉否定短语，不做反向取值
                phrase = remaining[max(0, idx - 4):idx + len(word)]
                remaining = remaining.replace(phrase, " ")
                continue
            result[key] = value
            matched = True
            remaining = remaining.replace(word, " ")
            break

    if not matched:
        result["temperature"] = 10
        result["contrast"] = 5

    for key in ("sharpness", "vignette"):
        result[key] = max(0, min(100, result[key]))
    for key in ("temperature", "brightness", "contrast", "saturation"):
        result[key] = max(-100, min(100, result[key]))
    return result


def plan(brief: Brief) -> Plan:
    """把校验过的 Brief 排成 3 步 Plan：风格化 → 检查 → 保存。"""
    validate_brief(brief)

    function_id = SCENARIO_TO_FUNCTION.get(brief.scenario)
    if function_id is None:
        raise PlannerError(f"不认识的场景：{brief.scenario}")

    # 未注册 / 未实现的能力在这里直接抛出，不吞掉
    capabilities.require(function_id)
    if function_id not in SUPPORTED_FUNCTIONS:
        raise PlannerError(
            f"「{capabilities.name_of(function_id)}」已登记，但还没接进 Agent 执行器；"
            "本轮支持整图风格化、多元素合成、智能调色、梗图与元素风格化。"
        )

    if function_id == "style.element":
        extra_text = (brief.extra or {}).get("extra_text", "")
        image_step = Step(
            id="element",
            kind="style.element",
            title=f"元素换风格「{brief.style or '默认'}」",
            detail=f"1 张元素图；风格：{brief.style or '按描述'}",
            params={
                "inputs": list(brief.inputs),
                "style": brief.style,
                "size": brief.output_size or "1K",
                "extra": extra_text,
                "hard_requirements": list(brief.hard_requirements),
                "hotspot": dict(brief.hotspot or {}),
            },
        )
    elif function_id == "color.adjust":
        extra_text = (brief.extra or {}).get("extra_text", "")
        params = color_params_from_text(f"{brief.goal} {extra_text}")
        image_step = Step(
            id="color",
            kind="color.adjust",
            title=f"调色「{_clip(brief.goal, 20)}」",
            detail=(
                f"亮度 {params['brightness']}｜对比 {params['contrast']}｜饱和 {params['saturation']}"
                f"｜冷暖 {params['temperature']}｜锐化 {params['sharpness']}｜暗角 {params['vignette']}"
            ),
            params={
                "inputs": list(brief.inputs),
                "params": params,
                "hotspot": dict(brief.hotspot or {}),
            },
        )
    elif function_id == "meme.generate":
        image_step = Step(
            id="meme",
            kind="meme.generate",
            title=f"梗图「{_clip(brief.goal, 24)}」",
            detail=f"{len(brief.inputs)} 张参考图；风格：{brief.style or '按描述'}",
            params={
                "prompt": str((brief.extra or {}).get("compose_prompt") or brief.goal),
                "inputs": list(brief.inputs),
                "style": brief.style,
                "size": brief.output_size or "2K",
                "hard_requirements": list(brief.hard_requirements),
                "hotspot": dict(brief.hotspot or {}),
            },
        )
    elif function_id == "workshop.compose":
        image_step = Step(
            id="compose",
            kind="workshop.compose",
            title=f"合成「{_clip(brief.goal, 24)}」",
            detail=f"{len(brief.inputs)} 张参考图；风格：{brief.style or '按描述'}",
            params={
                "prompt": str((brief.extra or {}).get("compose_prompt") or brief.goal),
                "inputs": list(brief.inputs),
                "style": brief.style,
                "size": brief.output_size or "2K",
                "hard_requirements": list(brief.hard_requirements),
                "hotspot": dict(brief.hotspot or {}),
            },
        )
    else:
        extra_text = (brief.extra or {}).get("extra_text", "")
        image_step = Step(
            id="style",
            kind="style.transfer",
            title=f"按「{brief.style}」渲染",
            detail=f"{len(brief.inputs)} 张输入；风格：{brief.style}",
            params={
                "style": brief.style,
                "extra": extra_text,
                "inputs": list(brief.inputs),
                "hard_requirements": list(brief.hard_requirements),
                "hotspot": dict(brief.hotspot or {}),
            },
        )

    return Plan(steps=[image_step, _critic_step(brief), _deliver_step()])


def _clip(text: str, limit: int) -> str:
    """99 号：步骤标题里的长描述截断时带省略号，别停在半句话上。"""
    raw = " ".join(str(text or "").split())
    return raw if len(raw) <= limit else raw[: limit - 1] + "…"


def _critic_step(brief: Brief) -> Step:
    labels = [HARD_LABELS[item] for item in brief.hard_requirements if item in HARD_LABELS]
    return Step(
        id="critic",
        kind="critic",
        title="检查硬要求",
        detail="、".join(labels) or "常规检查",
        params={"hard_requirements": list(brief.hard_requirements)},
    )


def _deliver_step() -> Step:
    return Step(
        id="deliver",
        kind="deliver",
        title="保存成品",
        detail="写入 outputs/",
        params={"output_dir": "outputs"},
    )


def describe_plan(plan_obj: Plan) -> list[str]:
    """3 行中文计划卡文案。"""
    lines: list[str] = []
    for index, step in enumerate(plan_obj.steps, start=1):
        detail = step.detail or step.title
        lines.append(f"{index}. {step.title}（{detail}）")
    return lines


def estimate(plan_obj: Plan) -> dict:
    """按步骤 kind 统计：图片步骤计数计价，调色只贡献时延。"""
    images = 0
    cost = 0.0
    low = None
    high = None

    for step in plan_obj.steps:
        spec = policy.CAPABILITIES.get(step.kind)
        if spec is None:
            continue
        if step.kind not in IMAGE_KINDS and step.kind != "color.adjust":
            continue
        if step.kind in IMAGE_KINDS:
            images += 1
            cost += spec.unit_cost_cny
        low = spec.latency_s[0] if low is None else min(low, spec.latency_s[0])
        high = spec.latency_s[1] if high is None else max(high, spec.latency_s[1])

    if low is None:
        return {"images": 0, "cost_cny": 0.0, "latency_s": (0, 0)}
    return {"images": images, "cost_cny": round(cost, 2), "latency_s": (low, high)}
