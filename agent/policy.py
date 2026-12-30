"""静态能力注册表：模型清单、任务路由、产品能力地图。

这里只放只读常量与纯函数，不做网络/文件 I/O，不读取 .env 的值，
只保存环境变量名，由调用方（gateway）在运行时自行解析。
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class PolicyError(Exception):
    """能力注册表异常，消息为中文。"""


@dataclass(frozen=True)
class ModelSpec:
    id: str
    provider: str
    kind: str
    env_key: str
    env_base: str
    env_model: str
    max_refs: int
    supports_rgba: bool
    unit_cost_cny: float
    strengths: tuple[str, ...]
    weaknesses: tuple[str, ...]
    reliability: dict[str, str]


MODELS: dict[str, ModelSpec] = {
    "seedream-4.0": ModelSpec(
        id="seedream-4.0",
        provider="seedream",
        kind="image",
        env_key="ARK_API_KEY",
        env_base="ARK_BASE_URL",
        env_model="ARK_EP_SEEDREAM",
        max_refs=14,
        supports_rgba=False,
        unit_cost_cny=0.12,
        strengths=("整图风格化稳定", "多参考图（≤14 张）", "2K 档位输出"),
        weaknesses=("整幅人物工笔不可靠", "海报文字会残留", "身份保持一般"),
        reliability={
            "古典油画": "ok",
            "水彩": "ok",
            "电影感": "beta",
            "赛博朋克": "ok",
            "国风工笔": "unreliable",
        },
    ),
    "qwen-image": ModelSpec(
        id="qwen-image",
        provider="qwen",
        kind="image",
        env_key="DASHSCOPE_API_KEY",
        env_base="QWEN_BASE_URL",
        env_model="QWEN_IMAGE_MODEL",
        max_refs=3,
        supports_rgba=False,
        unit_cost_cny=0.05,
        strengths=("指令编辑", "画面文字更稳"),
        weaknesses=("参考图仅 3 张", "整图风格一致性一般"),
        reliability={"国风工笔": "beta"},
    ),
    "zimage": ModelSpec(
        id="zimage",
        provider="zimage",
        kind="image",
        env_key="SILICONFLOW_API_KEY",
        env_base="ZIMAGE_BASE_URL",
        env_model="ZIMAGE_MODEL",
        max_refs=0,
        supports_rgba=False,
        unit_cost_cny=0.02,
        strengths=("纯文生图", "抗 AI 脸", "单价最低"),
        weaknesses=("不支持参考图", "无法做图生图与风格迁移"),
        reliability={},
    ),
    "ark-chat": ModelSpec(
        id="ark-chat",
        provider="ark",
        kind="chat",
        env_key="ARK_API_KEY",
        env_base="ARK_BASE_URL",
        env_model="ARK_EP_VISION",
        max_refs=0,
        supports_rgba=False,
        unit_cost_cny=0.002,
        strengths=("看图评审", "结构化 JSON 规划"),
        weaknesses=("不生成图片", "输出长度受限"),
        reliability={"看图评审": "ok", "结构化规划": "ok"},
    ),
}


TASK_ROUTES: dict[str, str] = {
    "style.transfer": "seedream-4.0",     # 整图风格化
    "style.element": "seedream-4.0",      # 单元素风格化（尚未实现）
    "workshop.compose": "seedream-4.0",   # 角色+场景+元素合成
    "meme.generate": "seedream-4.0",      # 梗图生成
    "image.create": "seedream-4.0",       # 106 号：自由创作（0–3 张参考图）
    "poster.text": "seedream-4.0",        # 带字成品
    "review.image": "ark-chat",           # 出图后回看
    "plan.text": "ark-chat",              # 规划/改提示词
}


@dataclass(frozen=True)
class FunctionSpec:
    id: str
    module: str
    entry: str
    status: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    limits: dict[str, str]
    latency_s: tuple[int, int]
    unit_cost_cny: float
    failure_modes: tuple[str, ...]
    suitable_for: tuple[str, ...]


CAPABILITIES: dict[str, FunctionSpec] = {
    "style.transfer": FunctionSpec(
        id="style.transfer",
        module="modules/stylize.py",
        entry="stylize",
        status="beta",
        inputs=("原图", "风格提示词", "补充描述", "风格参考图"),
        outputs=("风格化图片",),
        limits={"max_refs": "2", "size": "2K", "extra_chars": "120"},
        latency_s=(20, 90),
        unit_cost_cny=0.12,
        failure_modes=("工笔人像", "文字残留", "身份漂移"),
        suitable_for=("整图风格化", "人像与场景重绘"),
    ),
    "style.element": FunctionSpec(
        id="style.element",
        module="agent/runtime.py + modules/image_providers.py",
        entry="gateway.generate",
        status="beta",
        inputs=("元素/角色参考图", "风格", "补充描述"),
        outputs=("单元素风格图",),
        limits={"max_refs": "1", "size": "1K/2K", "background": "干净背景"},
        latency_s=(15, 60),
        unit_cost_cny=0.12,
        failure_modes=("造型漂移", "背景残留", "透明底未承诺"),
        suitable_for=("元素换画风", "梗元素素材"),
    ),
    "workshop.compose": FunctionSpec(
        id="workshop.compose",
        module="app.py + modules/image_providers.py",
        entry="_do_preview + generate_image",
        status="beta",
        inputs=("角色图", "场景描述", "元素参考图"),
        outputs=("合成图",),
        limits={"max_refs": "13", "size": "2K"},
        latency_s=(20, 120),
        unit_cost_cny=0.12,
        failure_modes=("元素漏画", "角色不一致"),
        suitable_for=("多参考合图",),
    ),
    "meme.generate": FunctionSpec(
        id="meme.generate",
        module="modules/meme.py + modules/meme_single.py",
        entry="build_meme_prompt / generate_meme",
        status="beta",
        inputs=("角色图", "元素参考图", "文案", "尺寸"),
        outputs=("梗图",),
        limits={"max_refs": "14", "size": "1K/2K/4K", "text": "可选"},
        latency_s=(20, 90),
        unit_cost_cny=0.12,
        failure_modes=("文字残留", "角色不一致", "元素漏画"),
        suitable_for=("梗图", "表情包", "多参考拼贴"),
    ),
    "image.create": FunctionSpec(
        id="image.create",
        module="agent/runtime.py + modules/gateway.py",
        entry="gateway.generate",
        status="beta",
        inputs=("文字描述", "0–3 张参考图"),
        outputs=("成图",),
        limits={"refs": "0-3", "size": "1K/2K/4K 或 宽x高"},
        latency_s=(20, 90),
        unit_cost_cny=0.12,
        failure_modes=("主体漂移", "元素漏画", "文字乱码"),
        suitable_for=("从零创作", "文字/参考图生图"),
    ),
    "caption.draw": FunctionSpec(
        id="caption.draw",
        module="modules/caption.py",
        entry="draw_caption",
        status="ready",
        inputs=("图片", "文本", "样式"),
        outputs=("加字图片",),
        limits={"font": "中文字体", "wrap": "自动换行"},
        latency_s=(1, 5),
        unit_cost_cny=0.0,
        failure_modes=("长文本溢出",),
        suitable_for=("字幕", "气泡", "自由文本"),
    ),
    "color.adjust": FunctionSpec(
        id="color.adjust",
        module="modules/color_adjust.py",
        entry="adjust",
        status="ready",
        inputs=("图片", "6 个参数"),
        outputs=("调色图片",),
        limits={"params": "6", "offline": "true"},
        latency_s=(1, 3),
        unit_cost_cny=0.0,
        failure_modes=("无",),
        suitable_for=("亮度", "对比", "饱和度", "冷暖", "暗角"),
    ),
    "trend.fetch": FunctionSpec(
        id="trend.fetch",
        module="modules/trending.py",
        entry="fetch_hotspots",
        status="beta",
        inputs=("数据源", "每源条数"),
        outputs=("热点列表",),
        limits={"sources": "B站/抖音/百度", "per_source": "5"},
        latency_s=(2, 15),
        unit_cost_cny=0.0,
        failure_modes=("反爬失败", "时效过期"),
        suitable_for=("找选题",),
    ),
    "research.event": FunctionSpec(
        id="research.event",
        module="modules/event_research.py",
        entry="research_event",
        status="beta",
        inputs=("标题", "描述", "来源链接"),
        outputs=("事件简报", "信任度"),
        limits={"cover": "封面+文本", "confidence": "高/中/低"},
        latency_s=(5, 40),
        unit_cost_cny=0.002,
        failure_modes=("来源失败降级",),
        suitable_for=("热点背景补全",),
    ),
    "style.extract": FunctionSpec(
        id="style.extract",
        module="modules/style_lab.py",
        entry="extract_style_from_images",
        status="beta",
        inputs=("1-N 张参考图",),
        outputs=("风格描述",),
        limits={"refs": "1-N"},
        latency_s=(5, 30),
        unit_cost_cny=0.002,
        failure_modes=("风格描述泛化",),
        suitable_for=("参考图转风格卡",),
    ),
}


def _env_ready(spec: ModelSpec) -> bool:
    """三个环境变量都非空才算可用；只判断有无，不返回变量值。"""
    return bool(os.getenv(spec.env_key)) and bool(os.getenv(spec.env_base)) and bool(
        os.getenv(spec.env_model)
    )


def resolve_model(task: str, model: str | None = None) -> ModelSpec:
    """按任务解析模型；显式 model 必须已注册。"""
    if task not in TASK_ROUTES:
        raise PolicyError(f"未注册的任务类型：{task}")
    capability = CAPABILITIES.get(task)
    if capability is not None and capability.status == "planned":
        raise PolicyError(f"任务 {task} 尚未实现（planned），不能路由到任何模型")
    if model is not None:
        spec = MODELS.get(model)
        if spec is None:
            raise PolicyError(f"未注册的模型：{model}")
        return spec
    return MODELS[TASK_ROUTES[task]]


def available_models() -> list[str]:
    """环境变量齐全的模型 id 列表。只返回 id，不返回任何变量值。"""
    return [model_id for model_id, spec in MODELS.items() if _env_ready(spec)]


def model_status() -> list[dict]:
    """模型清单摘要，供计划卡展示。"""
    result: list[dict] = []
    for model_id, spec in MODELS.items():
        result.append(
            {
                "id": model_id,
                "provider": spec.provider,
                "kind": spec.kind,
                "available": _env_ready(spec),
                "max_refs": spec.max_refs,
                "unit_cost_cny": spec.unit_cost_cny,
                "strengths": list(spec.strengths),
            }
        )
    return result


def function_status() -> list[dict]:
    """产品能力摘要，供计划卡与 Agent 自检。"""
    result: list[dict] = []
    for function_id, spec in CAPABILITIES.items():
        result.append(
            {
                "id": function_id,
                "status": spec.status,
                "limits": dict(spec.limits),
                "failure_modes": list(spec.failure_modes),
            }
        )
    return result
