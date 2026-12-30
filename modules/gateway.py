"""统一模型网关：Agent 与功能的唯一出网门面。

四件事：
1. 路由：按 task 从 agent.policy 解析模型；
2. 预算：调用前检查张数/金额/时长，超了抛 BudgetExceeded；
3. mock：IMAGE_STUDIO_MOCK=1 时本地合成结果，完全不发网络请求；
4. 记账：每次调用（成功或失败）写一行 runs/<run_id>/calls.jsonl。

底层异常（StylizeError / ImageProviderError 等）原样向上抛，本模块只负责记账。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

from agent import policy
from dotenv import load_dotenv

# policy.available_models() 依赖环境变量；gateway 是唯一出网点，在这里统一加载项目 .env
load_dotenv(Path(__file__).parent.parent / ".env", override=False)


class GatewayError(Exception):
    """网关异常：路由/预算/参数错误，消息为中文。"""


class BudgetExceeded(GatewayError):
    """预算不足：张数、金额或时长任一超限。"""


@dataclass
class Budget:
    max_images: int = 3
    max_cost_cny: float = 1.0
    max_seconds: int = 180
    images_used: int = 0
    cost_used_cny: float = 0.0
    started_at: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def remaining_images(self) -> int:
        return max(0, int(self.max_images) - int(self.images_used))

    def remaining_cost(self) -> float:
        return round(max(0.0, float(self.max_cost_cny) - float(self.cost_used_cny)), 4)

    def elapsed(self) -> float:
        return time.time() - float(self.started_at)

    def check(self, kind: str, est_cost: float) -> None:
        """调用前检查；不通过抛 BudgetExceeded，消息带剩余量。"""
        with self._lock:
            elapsed = self.elapsed()
            if elapsed > float(self.max_seconds):
                raise BudgetExceeded(
                    f"本次任务已超时：上限 {int(self.max_seconds)} 秒，已用 {elapsed:.0f} 秒。"
                )
            if kind == "image" and int(self.images_used) + 1 > int(self.max_images):
                raise BudgetExceeded(
                    f"生图额度不足：上限 {int(self.max_images)} 张，已用 {int(self.images_used)} 张，"
                    f"剩余 {self.remaining_images()} 张。"
                )
            if float(self.cost_used_cny) + float(est_cost) > float(self.max_cost_cny) + 1e-9:
                raise BudgetExceeded(
                    f"预算不足：上限 ¥{float(self.max_cost_cny):.2f}，已用 ¥{float(self.cost_used_cny):.2f}，"
                    f"剩余 ¥{self.remaining_cost():.2f}，本次需 ¥{float(est_cost):.2f}。"
                )

    def spend(self, kind: str, cost: float) -> None:
        with self._lock:
            if kind == "image":
                self.images_used = int(self.images_used) + 1
            self.cost_used_cny = round(float(self.cost_used_cny) + float(cost), 4)

    def snapshot(self) -> dict:
        return {
            "max_images": int(self.max_images),
            "max_cost_cny": float(self.max_cost_cny),
            "max_seconds": int(self.max_seconds),
            "images_used": int(self.images_used),
            "cost_used_cny": float(self.cost_used_cny),
        }


class Ledger:
    """calls.jsonl 追加器；持锁，多线程写不串行。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def read(self) -> list[dict]:
        if not self.path.is_file():
            return []
        rows: list[dict] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows


@dataclass
class RunContext:
    run_id: str
    goal: str
    budget: Budget
    mock: bool
    dir: Path
    ledger: Ledger


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    try:
        return int(str(value).strip()) if value not in (None, "") else int(default)
    except (TypeError, ValueError):
        return int(default)


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    try:
        return float(str(value).strip()) if value not in (None, "") else float(default)
    except (TypeError, ValueError):
        return float(default)


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in ("1", "true", "yes")


def new_run(
    goal: str,
    *,
    max_images: int | None = None,
    max_cost_cny: float | None = None,
    max_seconds: int | None = None,
    mock: bool | None = None,
    run_id: str | None = None,
    runs_root: Path | None = None,
) -> RunContext:
    """创建一次运行：定预算、定 mock、建目录、写 state.json。"""
    budget = Budget(
        max_images=_env_int("AGENT_MAX_IMAGES", 3) if max_images is None else int(max_images),
        max_cost_cny=_env_float("AGENT_MAX_COST_CNY", 1.0) if max_cost_cny is None else float(max_cost_cny),
        max_seconds=_env_int("AGENT_MAX_SECONDS", 180) if max_seconds is None else int(max_seconds),
    )
    use_mock = _env_flag("IMAGE_STUDIO_MOCK", False) if mock is None else bool(mock)
    if run_id is None:
        run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    if runs_root is None:
        runs_root = Path(__file__).parent.parent / "runs"
    run_dir = Path(runs_root) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    ledger = Ledger(run_dir / "calls.jsonl")
    context = RunContext(
        run_id=run_id,
        goal=goal,
        budget=budget,
        mock=use_mock,
        dir=run_dir,
        ledger=ledger,
    )
    state = {
        "run_id": run_id,
        "goal": goal,
        "budget": budget.snapshot(),
        "mock": use_mock,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "status": "running",
    }
    (run_dir / "state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return context


def _mock_dims(size: str = "2K") -> tuple[int, int]:
    """105 号：把 "宽x高" 按比例缩到最长边 768（8 的倍数）；档位/解析失败一律 768×768。"""
    text = str(size or "").strip().lower().replace("×", "x")
    match = re.fullmatch(r"(\d{2,5})x(\d{2,5})", text)
    if not match:
        return (768, 768)
    width, height = int(match.group(1)), int(match.group(2))
    if width <= 0 or height <= 0:
        return (768, 768)
    ratio = 768 / max(width, height)
    scaled_w = max(8, int(round(width * ratio / 8)) * 8)
    scaled_h = max(8, int(round(height * ratio / 8)) * 8)
    return (scaled_w, scaled_h)


def _mock_image(prompt: str, task: str, size: str = "2K") -> Image.Image:
    """768 长边的渐变占位图（按 size 的比例）；颜色由 prompt 的 sha1 决定，同 prompt 同图。"""
    digest = hashlib.sha1((prompt or "").encode("utf-8")).hexdigest()
    seed = bytes.fromhex(digest[:6])
    top = (60 + seed[0] % 120, 70 + seed[1] % 110, 100 + seed[2] % 120)
    bottom = (min(255, top[0] + 110), min(255, top[1] + 95), min(255, top[2] + 70))

    width, height = _mock_dims(size)
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * ratio) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)
    draw.rectangle([16, 16, width - 16, height - 16], outline=(255, 255, 255), width=2)
    draw.text((32, 32), "MOCK", fill=(255, 255, 255))
    draw.text((32, 56), str(task)[:40], fill=(255, 255, 255))
    draw.text((32, 80), digest[:8], fill=(255, 255, 255))
    return img


def _record(
    run: RunContext,
    *,
    task: str,
    spec: policy.ModelSpec | None,
    kind: str,
    refs: int,
    size: str,
    ok: bool,
    seconds: float,
    cost_cny: float,
    prompt_chars: int,
    error: str = "",
) -> None:
    run.ledger.append(
        {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "run_id": run.run_id,
            "task": task,
            "model": spec.id if spec is not None else "",
            "provider": spec.provider if spec is not None else "",
            "kind": kind,
            "refs": int(refs),
            "size": size,
            "ok": bool(ok),
            "seconds": round(float(seconds), 2),
            "cost_cny": round(float(cost_cny), 4),
            "prompt_chars": int(prompt_chars),
            "error": error,
            "mock": bool(run.mock),
        }
    )


def stylize(
    run: RunContext,
    img,
    style_prompt: str,
    extra: str = "",
    mode: str | None = None,
    style_refs: list | None = None,
    *,
    full_prompt: str = "",
    task: str = "style.transfer",
    model: str | None = None,
    size: str | None = None,
):
    """整图风格化：只允许 Seedream 接入点。

    99 号：`mode` 仅保留兼容；`full_prompt` 是 Agent 编译好的完整提示词（五段+创意画面）。
    105 号：`size` 透传给 Seedream（"2K" 或 "1728x2304"），mock 占位图也按此比例。
    """
    spec = policy.resolve_model(task, model)
    if spec.provider != "seedream":
        raise GatewayError(f"stylize 仅支持 Seedream 接入点，当前：{spec.provider}")

    size_label = str(size or "2K").strip() or "2K"
    refs = list(style_refs or [])
    run.budget.check("image", spec.unit_cost_cny)
    prompt_chars = len(str(full_prompt or "") or style_prompt or "") + len(extra or "")
    started = time.time()

    if run.mock:
        result = _mock_image(f"{style_prompt}|{extra}|{full_prompt}", task, size=size_label)
        seconds = time.time() - started
        run.budget.spend("image", 0.0)
        _record(
            run, task=task, spec=spec, kind="image", refs=len(refs), size=size_label,
            ok=True, seconds=seconds, cost_cny=0.0, prompt_chars=prompt_chars,
        )
        return result

    from modules import stylize as stylize_mod

    try:
        result = stylize_mod.stylize(
            img, style_prompt, extra=extra, mode=mode, style_refs=style_refs,
            full_prompt=full_prompt, size=size_label,
        )
    except Exception as exc:
        _record(
            run, task=task, spec=spec, kind="image", refs=len(refs), size=size_label,
            ok=False, seconds=time.time() - started, cost_cny=0.0,
            prompt_chars=prompt_chars, error=str(exc),
        )
        raise

    seconds = time.time() - started
    run.budget.spend("image", spec.unit_cost_cny)
    _record(
        run, task=task, spec=spec, kind="image", refs=len(refs), size=size_label,
        ok=True, seconds=seconds, cost_cny=spec.unit_cost_cny, prompt_chars=prompt_chars,
    )
    return result


def generate(
    run: RunContext,
    prompt: str,
    refs: list | None = None,
    size: str = "2K",
    *,
    task: str = "style.transfer",
    model: str | None = None,
):
    """通用生图：按 task 路由到 provider。"""
    spec = policy.resolve_model(task, model)
    if spec.kind != "image":
        raise GatewayError(f"任务 {task} 需要生图模型，当前解析到 {spec.id}（kind={spec.kind}）")

    refs = list(refs or [])
    run.budget.check("image", spec.unit_cost_cny)
    prompt_chars = len(prompt or "")
    started = time.time()

    if run.mock:
        result = _mock_image(prompt, task, size=size)
        seconds = time.time() - started
        run.budget.spend("image", 0.0)
        _record(
            run, task=task, spec=spec, kind="image", refs=len(refs), size=size,
            ok=True, seconds=seconds, cost_cny=0.0, prompt_chars=prompt_chars,
        )
        return result

    from modules import image_providers

    try:
        result = image_providers.generate_image(
            spec.provider, prompt, refs=refs or None, size=size
        )
    except Exception as exc:
        _record(
            run, task=task, spec=spec, kind="image", refs=len(refs), size=size,
            ok=False, seconds=time.time() - started, cost_cny=0.0,
            prompt_chars=prompt_chars, error=str(exc),
        )
        raise

    seconds = time.time() - started
    run.budget.spend("image", spec.unit_cost_cny)
    _record(
        run, task=task, spec=spec, kind="image", refs=len(refs), size=size,
        ok=True, seconds=seconds, cost_cny=spec.unit_cost_cny, prompt_chars=prompt_chars,
    )
    return result


def chat(
    run: RunContext,
    system_prompt: str,
    user_prompt: str,
    *,
    extra_user_content: list | None = None,
    task: str = "plan.text",
    model: str | None = None,
) -> str | None:
    """对话/看图：返回文本，失败返回 None（已记账）。"""
    spec = policy.resolve_model(task, model)
    if spec.kind != "chat":
        raise GatewayError(f"任务 {task} 需要对话模型，当前解析到 {spec.id}（kind={spec.kind}）")

    refs = 0
    for item in extra_user_content or []:
        if isinstance(item, dict) and item.get("type") == "image_url":
            refs += 1
    run.budget.check("chat", spec.unit_cost_cny)
    prompt_chars = len(system_prompt or "") + len(user_prompt or "")
    started = time.time()

    if run.mock:
        text = "【MOCK】" + (user_prompt or "")[:80]
        seconds = time.time() - started
        run.budget.spend("chat", 0.0)
        _record(
            run, task=task, spec=spec, kind="chat", refs=refs, size="",
            ok=True, seconds=seconds, cost_cny=0.0, prompt_chars=prompt_chars,
        )
        return text

    from modules import ark_chat

    try:
        text = ark_chat.call_ark_chat(
            system_prompt, user_prompt, extra_user_content=extra_user_content
        )
    except Exception as exc:
        _record(
            run, task=task, spec=spec, kind="chat", refs=refs, size="",
            ok=False, seconds=time.time() - started, cost_cny=0.0,
            prompt_chars=prompt_chars, error=str(exc),
        )
        raise

    seconds = time.time() - started
    if text is None:
        _record(
            run, task=task, spec=spec, kind="chat", refs=refs, size="",
            ok=False, seconds=seconds, cost_cny=0.0, prompt_chars=prompt_chars,
            error="chat 返回空（可能未配置 ARK_API_KEY / ARK_EP_VISION）",
        )
        return None

    run.budget.spend("chat", spec.unit_cost_cny)
    _record(
        run, task=task, spec=spec, kind="chat", refs=refs, size="",
        ok=True, seconds=seconds, cost_cny=spec.unit_cost_cny, prompt_chars=prompt_chars,
    )
    return text
