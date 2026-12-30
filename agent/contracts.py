"""Agent 数据契约：Brief（意图）、Step（步骤）、Run（运行）的统一结构。

全部可 JSON 序列化，保证 runs/ 里的状态能被下一次会话原样读回。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from uuid import uuid4

# 场景：auto 由 Agent 根据输入推断，其余为显式指定
SCENARIOS = {
    "auto": "自动判断",
    "style": "风格化",
    "compose": "多元素合成",
    "element": "元素风格化",
    "meme": "梗图",
    "color": "智能调色",
    "create": "自由创作",
}
SCENARIO_KEYS = list(SCENARIOS)

STEP_STATUS = ("pending", "running", "done", "failed", "skipped", "cancelled")


def new_run_id() -> str:
    """运行 ID：时间戳 + 短随机，便于按时间排序。"""
    return datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6]


@dataclass
class Brief:
    """一次创作任务的意图。字段故意保持少而硬，避免变成第二个提示词输入框。"""

    goal: str = ""
    scenario: str = "auto"
    subject: str = ""
    usage: str = ""
    mood: str = ""
    avoid: list[str] = field(default_factory=list)
    style_hint: str = ""
    output_size: str = "2K"
    # 105 号：规范画幅（键见 agent.brief.ASPECT_SIZES）；空串 = 沿用 output_size 默认方图
    aspect: str = ""
    budget_cny: float = 1.0
    max_images: int = 3
    source_image: str | None = None
    wants_text: bool = False
    # 107 号：成品字幕（后期本地叠加；空 = 不加字）
    caption: str = ""
    caption_style: str = "subtitle"
    # 108 号：组图分镜 [{title?, visual, caption?, caption_style?, extra?, style?, size?}]
    shots: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    # A1-1 追加：精确风格名、硬要求、多输入、时限、热点
    # 99 号：mode 不再区分轻量/彻底，固定「标准」（旧数据里的值在 validate_brief 里归一到标准）
    style: str = ""
    mode: str = "标准"
    hard_requirements: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    max_seconds: int = 180
    hotspot: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Brief":
        data = dict(data or {})
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in allowed})


@dataclass
class Step:
    """计划中的一步。kind 决定由哪个 handler 执行。"""

    id: str
    kind: str
    title: str
    detail: str = ""
    status: str = "pending"
    note: str = ""
    seconds: float = 0.0
    attempts: int = 0
    error: str = ""
    output: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Step":
        return cls(**{k: v for k, v in dict(data or {}).items() if k in cls.__dataclass_fields__})  # type: ignore[attr-defined]


@dataclass
class Plan:
    """一次创作的全部步骤。可 JSON 往返，用于 state.json 持久化。"""

    steps: list[Step] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"steps": [step.to_dict() for step in self.steps]}

    @classmethod
    def from_dict(cls, data: dict | None) -> "Plan":
        data = dict(data or {})
        steps = [Step.from_dict(item) for item in data.get("steps") or []]
        return cls(steps=steps)

    def pending_steps(self) -> list[Step]:
        """还没跑完的步骤：pending 或崩溃残留的 running。"""
        return [step for step in self.steps if step.status in ("pending", "running")]

    def is_done(self) -> bool:
        return all(step.status in ("done", "skipped") for step in self.steps)


@dataclass
class StepResult:
    """handler 的统一返回：更新状态 + 可选的人话说明。"""

    ok: bool = True
    note: str = ""
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)
