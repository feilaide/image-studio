"""产品能力地图：10 项能力的统一中文视图，供计划卡与 Agent 自检。

只读 agent/policy.py 的静态注册表，不做网络/文件 I/O。
"""

from __future__ import annotations

from agent import policy


class CapabilityError(Exception):
    """能力查询异常，消息为中文。"""


STATUS_LABELS = {"ready": "可用", "beta": "可用（需复核）", "planned": "未实现"}

# 产品对用户展示的 10 项能力，顺序即表格顺序
NAMES = {
    "style.transfer": "整图风格化",
    "style.element": "元素风格化",
    "workshop.compose": "多元素合成",
    "meme.generate": "梗图生成",
    "image.create": "自由创作（文生图）",
    "caption.draw": "画面加字",
    "color.adjust": "智能调色",
    "trend.fetch": "热点抓取",
    "research.event": "事件简报",
    "style.extract": "风格提炼",
}


def name_of(function_id: str) -> str:
    """能力中文名；未登记时退回 id 本身。"""
    return NAMES.get(function_id, function_id)


def rows() -> list[dict]:
    """10 项能力的扁平摘要，顺序稳定（按 NAMES 的插入顺序）。"""
    result: list[dict] = []
    for function_id, name in NAMES.items():
        spec = policy.CAPABILITIES.get(function_id)
        if spec is None:
            continue
        result.append(
            {
                "id": function_id,
                "name": name,
                "status": spec.status,
                "status_label": STATUS_LABELS.get(spec.status, spec.status),
                "module": spec.module,
                "entry": spec.entry,
                "inputs": list(spec.inputs),
                "outputs": list(spec.outputs),
                "limits": dict(spec.limits),
                "latency_s": spec.latency_s,
                "unit_cost_cny": spec.unit_cost_cny,
                "failure_modes": list(spec.failure_modes),
                "suitable_for": list(spec.suitable_for),
            }
        )
    return result


def render_markdown() -> str:
    """中文 Markdown 表格，可直接贴进计划卡或报告。"""
    lines = [
        "| 能力 | 状态 | 能做什么 | 限制 | 失败模式 | 单价（元） | 时延（秒） |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows():
        limits = "；".join(f"{key}={value}" for key, value in row["limits"].items()) or "—"
        latency = f"{row['latency_s'][0]}–{row['latency_s'][1]}"
        lines.append(
            "| {name} | {status} | {suitable} | {limits} | {failures} | {cost:.2f} | {latency} |".format(
                name=row["name"],
                status=row["status_label"],
                suitable="、".join(row["suitable_for"]) or "—",
                limits=limits,
                failures="、".join(row["failure_modes"]) or "—",
                cost=row["unit_cost_cny"],
                latency=latency,
            )
        )
    return "\n".join(lines)


def require(function_id: str) -> policy.FunctionSpec:
    """取能力定义；未注册或未实现时抛 CapabilityError。"""
    spec = policy.CAPABILITIES.get(function_id)
    if spec is None:
        raise CapabilityError(f"未注册的能力：{function_id}")
    if spec.status == "planned":
        raise CapabilityError(f"「{name_of(function_id)}」还没实现，不能排进计划")
    return spec
