"""A6 后端自动创作：选题 → 批量出图 → 入作品库（开发者自用 CLI）。

边界：
- 默认演练模式（mock）：不花钱、不出网，出的占位图；`--real` 才真调 Seedream；
- 不 import agent.ui / app；只复用 hotspot / brief / AgentRuntime / policy / style_lab；
- 只写 runs/auto/（manifest、used.json），成品落 outputs/ 交给作品库扫；
- 一次命令 = 一批，不做定时调度。
"""

from __future__ import annotations

import argparse
import json
import re
import uuid
from datetime import datetime
from pathlib import Path

from agent import hotspot, ideator, policy, researcher, scout, series_director
from agent.brief import Brief, BriefError, detect_aspect, normalize_aspect
from agent.runtime import AgentRuntime
from modules import style_lab

DEFAULT_COUNT = 3
DEFAULT_STYLE_ROTATION = ("水彩", "古典油画", "赛博朋克")   # 三个 reliability=ok 的稳妥风格
DIRECTION_IDS = ("faithful", "contrast", "poster")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = PROJECT_ROOT / "assets" / "samples"

_PET_WORDS = ("柯基", "狗", "猫", "宠物")
_SCENERY_WORDS = ("湖", "山", "风景", "景", "天空", "城市")


def _sample_for(text: str) -> str:
    """按关键词挑内置底图，只返回文件名。"""
    content = str(text or "")
    if any(word in content for word in _PET_WORDS):
        return "style_sample_corgi.jpg"
    if any(word in content for word in _SCENERY_WORDS):
        return "style_sample_lake.jpg"
    return "style_sample_portrait.jpg"


def _style_names() -> set[str]:
    try:
        return {
            str(item.get("name") or "").strip()
            for item in style_lab.list_styles()
            if item.get("name")
        }
    except Exception:
        return set()


def _clean_topics(topics) -> list[str]:
    """手输选题：逗号/分号/顿号/换行都算分隔，去空、去重、截 500 字。"""
    if isinstance(topics, str):
        parts = re.split(r"[,，;；、\n]+", topics)
    elif isinstance(topics, (list, tuple)):
        parts = [str(item) for item in topics]
    else:
        parts = []
    seen: set[str] = set()
    cleaned: list[str] = []
    for part in parts:
        text = str(part).strip()[:500]
        if text and text not in seen:
            seen.add(text)
            cleaned.append(text)
    return cleaned


def pick_topics(
    count=DEFAULT_COUNT,
    *,
    topics=None,
    direction="rotate",
    loader=None,
    exclude_ids=(),
) -> list[dict]:
    """选题：给了 topics 就按手输，否则从本地热点库挑（已过敏感词）。"""
    try:
        want = int(count)
    except (TypeError, ValueError):
        want = DEFAULT_COUNT
    if want <= 0:
        return []

    given = _clean_topics(topics)
    if given:
        return [
            {
                "kind": "topic",
                "id": "",
                "event": text[:60],
                "source": "",
                "direction_id": "free",
                "direction_label": "自由命题",
                "goal": text,
                "extra": "",
                "style": "",
                "hotspot": {},
            }
            for text in given
        ]

    skipped = {str(item) for item in (exclude_ids or ())}
    picked: list[dict] = []
    for candidate in hotspot.load_candidates(hotspot.MAX_LIMIT, loader=loader):
        if len(picked) >= want:
            break
        if str(candidate.get("id") or "") in skipped:
            continue
        dirs = hotspot.suggest_directions(candidate, limit=3)
        if not dirs:
            continue
        if direction == "rotate":
            chosen = dirs[len(picked) % len(dirs)]
        else:
            chosen = next((item for item in dirs if item.get("id") == direction), dirs[0])
        picked.append(
            {
                "kind": "hotspot",
                "id": candidate.get("id", ""),
                "event": candidate.get("event", ""),
                "source": candidate.get("source", ""),
                "direction_id": chosen["id"],
                "direction_label": chosen["label"],
                "goal": chosen["goal"],
                "extra": chosen["extra"],
                "style": candidate.get("style", ""),
                "hotspot": {
                    "event": candidate.get("event", ""),
                    "source": candidate.get("source", ""),
                    "meme_point": candidate.get("meme_point", ""),
                    "role": candidate.get("role", ""),
                    "scene": candidate.get("scene", ""),
                    "elements": list(candidate.get("elements") or []),
                },
            }
        )
    return picked


def _is_unreliable(style: str) -> bool:
    """风格是否在任何模型的 reliability 里被标成 unreliable（国风工笔）。"""
    name = str(style or "").strip()
    if not name:
        return False
    for spec in policy.MODELS.values():
        if (getattr(spec, "reliability", {}) or {}).get(name) == "unreliable":
            return True
    return False


def _pick_style(topic: dict, style: str, index: int, names: set[str]) -> str:
    """风格优先序：显式参数 → 候选风格（可不可靠就用）→ 稳妥轮换。"""
    explicit = str(style or "").strip()
    if explicit and (not names or explicit in names):
        return explicit
    candidate = str((topic or {}).get("style") or "").strip()
    if candidate and (not names or candidate in names) and not _is_unreliable(candidate):
        return candidate
    return DEFAULT_STYLE_ROTATION[int(index) % len(DEFAULT_STYLE_ROTATION)]


def _shot_count(goal: str, shots) -> int:
    """组图张数：显式 2~4 优先（>4 收到 4，1 = 强制单张）；0/空 = 从文字里认「一组/3 张/组图」。"""
    try:
        want = int(shots or 0)
    except (TypeError, ValueError):
        want = 0
    if want == 1:
        return 0
    if want >= 2:
        return min(4, want)
    detected = series_director.detect_shots(goal)
    return detected if detected >= 2 else 0


def build_brief(
    topic: dict, *, image=None, style="", index=0, aspect="", shots=0, mock=True
) -> Brief:
    """把一条选题变成可直接排计划的安全 Brief。

    单张（默认）：风格化 / 1 张 / 样例底图，行为与以前一致；
    115 号：`shots` 或文字里要「一组/3 张」时走组图自由创作（0 张参考图 + 分镜 + 梗卡）。
    """
    data = topic if isinstance(topic, dict) else {}
    goal = str(data.get("goal") or "").strip()[:500] or "围绕眼前的热点做一张有传播点的图"
    aspect_value = normalize_aspect(aspect) or detect_aspect(goal)

    count = _shot_count(goal, shots)
    if count >= 2:
        lore = researcher.research(goal, mock=bool(mock))
        explicit = str(style or "").strip()
        names = _style_names()
        picked = (
            explicit
            if (explicit and explicit != "rotate" and (not names or explicit in names))
            else ""
        )
        storyboard = series_director.make_shots(
            goal, count=count, concept={}, lore=lore, mock=bool(mock), style=picked
        )
        # 117 号：组图没指定画幅就整组默认 3:4
        if not aspect_value:
            aspect_value = series_director.SERIES_DEFAULT_ASPECT
        # 组图是自由创作：不套风格轮换，风格只认显式指定（听需求/梗卡）
        extra = {"raw": goal, "extra_text": goal, "compose_prompt": goal}
        if lore:
            extra["lore"] = lore
        return Brief(
            goal=goal,
            scenario="create",
            style=picked,
            style_hint=picked,
            mode="标准",
            hard_requirements=[],
            inputs=[],
            max_images=count,
            max_seconds=300,
            budget_cny=min(2.0, round(0.2 * count, 2)),
            hotspot=dict(data.get("hotspot") or {}),
            extra=extra,
            output_size="2K",
            aspect=aspect_value,
            shots=storyboard,
        )

    picked = _pick_style(data, style, index, _style_names())

    if image:
        img = Path(str(image))
        if not img.is_absolute():
            img = PROJECT_ROOT / img
    else:
        img = SAMPLES_DIR / _sample_for(f"{data.get('goal', '')} {data.get('event', '')}")
    if not img.is_file():
        fallback = SAMPLES_DIR / "style_sample_portrait.jpg"
        if fallback.is_file():
            img = fallback
        else:
            raise BriefError(f"找不到底图：{img}")

    hards = ["no_face_change"] if "portrait" in img.name else []
    return Brief(
        goal=goal,
        scenario="style",
        style=picked,
        style_hint=picked,
        mode="标准",
        hard_requirements=hards,
        inputs=[str(img)],
        max_images=1,
        max_seconds=180,
        budget_cny=0.5,
        hotspot=dict(data.get("hotspot") or {}),
        extra={
            "raw": data.get("goal", ""),
            "extra_text": data.get("extra") or "",
            "compose_prompt": data.get("extra") or "",
        },
        output_size="2K",
        aspect=aspect_value,
        source_image=str(img),
    )


def _load_used(path: Path) -> list[str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    ids = data.get("ids") if isinstance(data, dict) else data
    if not isinstance(ids, list):
        return []
    return [str(item) for item in ids if str(item).strip()]


def _save_used(path: Path, ids) -> None:
    """追加并保留最近 200 个，重复 id 不再写。"""
    merged = _load_used(path)
    for item in ids:
        text = str(item or "").strip()
        if text and text not in merged:
            merged.append(text)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"ids": merged[-200:]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _batch_id() -> str:
    return f"auto_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"


def run_batch(
    count=DEFAULT_COUNT,
    *,
    topics=None,
    direction="rotate",
    style="rotate",
    input_path=None,
    mock=True,
    max_cost=1.0,
    outputs_dir=None,
    runs_root=None,
    loader=None,
    exclude_ids=(),
    plan_only=False,
    use_history=False,
    aspect="",
    shots=0,
) -> dict:
    """跑一批：选题 → 预算闸门 → 逐条 prepare/run → manifest。单条失败不中断。"""
    base = Path(runs_root) if runs_root else PROJECT_ROOT / "runs"
    used_file = base / "auto" / "used.json"
    skip_ids = {str(item) for item in (exclude_ids or ()) if str(item).strip()}
    if use_history:
        skip_ids.update(_load_used(used_file))

    picked = pick_topics(
        count,
        topics=topics,
        direction=direction,
        loader=loader,
        exclude_ids=tuple(skip_ids),
    )
    batch_id = _batch_id()
    manifest = {
        "batch_id": batch_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "mock": bool(mock),
        "count": 0,
        "max_cost": float(max_cost),
        "plan_only": bool(plan_only),
        "items": [],
        "totals": {"done": 0, "failed": 0, "skipped": 0, "planned": 0, "cost_cny": 0.0, "images": 0},
        "note": "没有可用选题" if not picked else "",
    }
    if not picked:
        return manifest

    unit = float(policy.MODELS["seedream-4.0"].unit_cost_cny)
    estimated = 0.0
    items: list[dict] = []

    for index, topic in enumerate(picked):
        item = {
            "index": index + 1,
            "status": "",
            "topic": topic.get("event", ""),
            "topic_id": topic.get("id", ""),
            "direction": topic.get("direction_id", ""),
            "direction_label": topic.get("direction_label", ""),
            "goal": topic.get("goal", ""),
            "style": "",
            "concept": "",
            "route": "",
            "image": "",
            "run_id": "",
            "final": "",
            # 115 号：组图（1 = 单张；>=2 = 组图张数）
            "shot_count": 0,
            "finals": [],
            "storyboard": [],
            "attempts": 0,
            "images_used": 0,
            "cost_cny": 0.0,
            "seconds": 0.0,
            "error": "",
        }

        try:
            style_arg = "" if str(style) == "rotate" else str(style)
            brief = build_brief(
                topic,
                image=input_path,
                style=style_arg,
                index=index,
                aspect=aspect,
                shots=shots,
                mock=bool(mock),
            )
            storyboard = [
                dict(shot) for shot in (brief.shots or []) if isinstance(shot, dict)
            ]
            group = len(storyboard) >= 2
            est = unit * (len(storyboard) if group else 1)
            # 115 号：预算闸门挪到「知道这条要出几张」之后
            if estimated + est > float(max_cost) + 1e-9:
                item.update({"status": "skipped", "reason": "预算不足"})
                items.append(item)
                continue
            item["shot_count"] = len(storyboard) if group else 1
            if group:
                item["storyboard"] = [
                    {
                        "index": position,
                        "title": str(shot.get("title") or ""),
                        "caption": str(shot.get("caption") or ""),
                    }
                    for position, shot in enumerate(storyboard, start=1)
                ]
            # 99/101 号：真实模式下先读图画像 → 定路线 → 写概念 → 自检；组图不跑（分镜本身就是创意）
            if not mock and not plan_only and not group:
                text_core = f"{topic.get('event', '')} {brief.goal}".strip()
                subject = None
                try:
                    if brief.inputs:
                        subject = scout.read_subject(brief.inputs[0]) or None
                except Exception:
                    subject = None
                wants_meme = any(
                    word in text_core for word in ideator.WANTS_MEME_WORDS
                )
                candidate = topic.get("hotspot") or topic
                hotspot_arg = None
                try:
                    if isinstance(candidate, dict) and hotspot.is_safe(candidate):
                        hotspot_arg = candidate
                except Exception:
                    hotspot_arg = None

                def _concept(**extra_kwargs):
                    try:
                        return ideator.make_concept(
                            text_core,
                            style=brief.style,
                            scenario="style",
                            has_image=bool(brief.inputs),
                            subject=subject,
                            hotspot=hotspot_arg,
                            wants_meme=wants_meme,
                            **extra_kwargs,
                        )
                    except Exception:
                        return {}

                concept = _concept()
                if concept:
                    try:
                        score, issues = ideator.review_concept(
                            concept,
                            subject=subject,
                            style=brief.style,
                            wants_meme=wants_meme,
                        )
                    except Exception:
                        score, issues = 5, []
                    if int(score) < 3 and issues:
                        concept = _concept(prev=concept, issues=issues) or concept
                # swap / 空概念 → 再要一次美感路线；仍不行就按 99 号兜底不挂概念
                if not concept or concept.get("route") == "swap":
                    try:
                        aesthetic = ideator.make_concept(
                            text_core,
                            style=brief.style,
                            scenario="style",
                            has_image=bool(brief.inputs),
                            subject=subject,
                            hotspot=None,
                            wants_meme=False,
                        )
                    except Exception:
                        aesthetic = {}
                    if aesthetic and aesthetic.get("route") != "swap":
                        concept = aesthetic
                    else:
                        concept = {}
                if concept:
                    brief.extra = {**(brief.extra or {}), "concept": concept}
                    item["concept"] = str(concept.get("title") or "")
                    item["route"] = str(concept.get("route") or "")
            item["style"] = brief.style
            item["image"] = Path(brief.inputs[0]).name if brief.inputs else ""
            estimated += est

            if plan_only:
                item.update({"status": "planned", "estimate_cny": round(est, 2)})
                items.append(item)
                continue

            runtime = AgentRuntime(
                runs_root=runs_root,
                outputs_dir=outputs_dir,
                mock=bool(mock),
            )
            runtime.prepare(brief)
            summary = runtime.run()
            final = str(summary.get("final") or "")
            finals = [str(p) for p in (summary.get("finals") or []) if str(p)]
            if not finals and final:
                finals = [final]
            ok = (
                summary.get("status") == "done"
                and bool(finals)
                and all(Path(p).is_file() for p in finals)
            )
            item.update(
                {
                    "status": "done" if ok else "failed",
                    "run_id": summary.get("run_id", ""),
                    "final": final,
                    "finals": finals,
                    "attempts": len(summary.get("attempts") or []),
                    "images_used": summary.get("images_used", 0),
                    "cost_cny": summary.get("cost_used_cny", 0.0),
                    "seconds": summary.get("seconds", 0.0),
                    "error": summary.get("error", ""),
                }
            )
            if group:
                item["shots"] = [
                    {key: row.get(key) for key in ("shot", "title", "caption", "passed", "score")}
                    for row in (summary.get("shots") or [])
                    if isinstance(row, dict)
                ]
        except Exception as exc:  # 单条失败不打断整批
            item.update({"status": "failed", "error": str(exc)})
        items.append(item)

    totals = {"done": 0, "failed": 0, "skipped": 0, "planned": 0, "cost_cny": 0.0, "images": 0}
    for item in items:
        status = item.get("status")
        if status in ("done", "failed", "skipped", "planned"):
            totals[status] += 1
        totals["cost_cny"] += float(item.get("cost_cny") or 0.0)
        totals["images"] += int(item.get("images_used") or 0)
    totals["cost_cny"] = round(totals["cost_cny"], 4)

    manifest.update({"count": len(items), "items": items, "totals": totals})
    if plan_only:
        return manifest

    manifest_path = base / "auto" / batch_id / "manifest.json"
    manifest["manifest_path"] = str(manifest_path)
    if use_history:
        done_ids = [
            item["topic_id"]
            for item in items
            if item.get("status") == "done" and item.get("topic_id")
        ]
        if done_ids:
            _save_used(used_file, done_ids)
        manifest["used_file"] = str(used_file)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest


def _mode_text(manifest: dict) -> str:
    return "演练模式" if manifest.get("mock") else "真实模式"


def _topic_head(item: dict) -> str:
    kind = "热点" if item.get("topic_id") else "自由"
    return f"{item.get('index')}. [{kind}] {str(item.get('topic') or '')[:16]}"


def format_plan(manifest: dict) -> str:
    """终端清单：只看选题和计划（不出图时用）。"""
    data = manifest if isinstance(manifest, dict) else {}
    items = data.get("items") or []
    lines = [
        f"自动创作 · {_mode_text(data)} · 批次 {data.get('batch_id', '')}"
        f"（选题 {len(items)} 条，预算上限 ¥{float(data.get('max_cost') or 0):.2f}）"
    ]
    if not items:
        lines.append(f"（{data.get('note') or '没有可用选题'}）")
        return "\n".join(lines)

    for item in items:
        parts = [
            _topic_head(item),
            f"方向：{item.get('direction_label') or '自由命题'}",
            f"风格：{item.get('style') or '—'}",
        ]
        if int(item.get("shot_count") or 0) >= 2:
            parts.append(f"分镜：{int(item.get('shot_count'))} 张")
        parts.append(f"底图：{item.get('image') or '—'}")
        if data.get("plan_only"):
            parts.append(f"预估 ¥{float(item.get('estimate_cny') or 0):.2f}")
        lines.append(" ｜ ".join(parts))

    if data.get("plan_only"):
        lines.append("只看了选题，没有出图；去掉 --plan-only 就会按这个清单开始创作。")
    return "\n".join(lines)


def _relative(path: str) -> str:
    if not path:
        return ""
    try:
        return str(Path(path).resolve().relative_to(PROJECT_ROOT.resolve()))
    except (ValueError, OSError):
        return str(path)


_STATUS_TEXT = {"done": "成功", "failed": "失败", "skipped": "跳过", "planned": "仅计划"}
_ROUTE_TEXT = {"aesthetic": "美感大片", "meme": "反差梗", "swap": "建议换图"}


def format_manifest(manifest: dict) -> str:
    """终端清单：每项带状态 / 成品 / 失败原因 + 末尾汇总。"""
    data = manifest if isinstance(manifest, dict) else {}
    items = data.get("items") or []
    lines = [
        f"自动创作 · {_mode_text(data)} · 批次 {data.get('batch_id', '')}"
        f"（选题 {len(items)} 条，预算上限 ¥{float(data.get('max_cost') or 0):.2f}）"
    ]
    if not items:
        lines.append(f"（{data.get('note') or '没有可用选题'}）")
        return "\n".join(lines)

    for item in items:
        status = str(item.get("status") or "")
        parts = [
            _topic_head(item),
            f"方向：{item.get('direction_label') or '自由命题'}",
            f"风格：{item.get('style') or '—'}",
        ]
        if int(item.get("shot_count") or 0) >= 2:
            parts.append(f"分镜：{int(item.get('shot_count'))} 张")
        parts.append(f"底图：{item.get('image') or '—'}")
        parts.append(f"状态：{_STATUS_TEXT.get(status, status or '—')}")
        if item.get("concept"):
            route_text = _ROUTE_TEXT.get(str(item.get("route") or ""), "")
            parts.insert(
                3,
                f"创意：《{item['concept']}》" + (f" · {route_text}" if route_text else ""),
            )
        if item.get("final"):
            parts.append(f"成品：{_relative(item['final'])}")
        if item.get("error"):
            parts.append(f"原因：{item['error']}")
        elif item.get("reason"):
            parts.append(f"原因：{item['reason']}")
        lines.append(" ｜ ".join(parts))

        storyboard = [row for row in (item.get("storyboard") or []) if isinstance(row, dict)]
        if len(storyboard) >= 2:
            rows = []
            for row in storyboard:
                title = str(row.get("title") or "")
                caption = str(row.get("caption") or "")
                head = f"{row.get('index')}.{title}" if title else str(row.get("index"))
                rows.append(f"{head}《{caption}》" if caption else head)
            lines.append("    分镜：" + " ".join(rows))

    totals = data.get("totals") or {}
    done = int(totals.get("done") or 0)
    failed = int(totals.get("failed") or 0)
    skipped = int(totals.get("skipped") or 0)
    summary = [f"成功 {done}"]
    if failed:
        summary.append(f"失败 {failed}")
    if skipped:
        summary.append(f"跳过 {skipped}")
    cost = float(totals.get("cost_cny") or 0.0)
    cost_note = "（演练）" if data.get("mock") else ""
    seconds = sum(float(item.get("seconds") or 0.0) for item in items)
    lines.append(f"完成：{' · '.join(summary)} ｜ 实际花费 ¥{cost:.2f}{cost_note} ｜ 用时 {seconds:.1f}s")

    finals: list[str] = []
    for item in items:
        # 115 号：组图把整组 finals 都铺开（单张仍是那 1 条，行为不变）
        finals.extend(
            str(p)
            for p in (item.get("finals") or ([item["final"]] if item.get("final") else []))
            if str(p)
        )
    if finals:
        lines.append("成品（已进作品库 outputs/）：")
        lines.extend(f"  - {_relative(path)}" for path in finals)
    else:
        lines.append("本批没有成品")

    if data.get("manifest_path"):
        lines.append(f"批次清单：{_relative(data['manifest_path'])}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="agent.auto",
        description="自动创作：选题 → 批量出图 → 入作品库（默认演练模式，不花钱不出网）",
    )
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="选题条数（--topics 给定时忽略）")
    parser.add_argument("--topics", default="", help="手输选题，逗号/分号/顿号分隔（整句需求请改用 --topic，不会被拆分）")
    parser.add_argument("--topic", default="", help="单条选题：整句照原样使用，不按逗号/顿号拆分（适合自然语言创作需求）")
    parser.add_argument("--direction", default="rotate", choices=("rotate",) + DIRECTION_IDS)
    parser.add_argument("--style", default="rotate", help="rotate 或某个内置风格名")
    parser.add_argument(
        "--aspect", default="",
        help="画幅：1:1/3:4/4:3/9:16/16:9/3:2/2:3/21:9，不填则从选题文字里认",
    )
    parser.add_argument(
        "--shots", type=int, default=0,
        help="组图张数 2~4（0=从选题文字里自动认「一组/3张/组图」；1=强制单张）",
    )
    parser.add_argument("--input", dest="input_path", default="", help="指定底图（默认按选题关键词挑样例）")
    parser.add_argument("--real", action="store_true", help="真出图（默认演练：不花钱、不出网）")
    parser.add_argument("--max-cost", dest="max_cost", type=float, default=1.0, help="本批预估花费上限（¥）")
    parser.add_argument("--plan-only", dest="plan_only", action="store_true", help="只看选题和计划，不出图不写文件")
    parser.add_argument("--no-dedupe", dest="no_dedupe", action="store_true", help="不用 used.json 历史去重")
    parser.add_argument("--out-dir", dest="out_dir", default="", help="成品目录（测试/隔离用）")
    parser.add_argument("--runs-dir", dest="runs_dir", default="", help="运行目录（测试/隔离用）")
    args = parser.parse_args(argv)

    # --topic 是整句单条（不拆分）；--topics 才是逗号/顿号分隔的多条列表
    single = str(args.topic or "").strip()
    topics_arg = [single] if single else (args.topics or None)
    try:
        manifest = run_batch(
            args.count,
            topics=topics_arg,
            direction=args.direction,
            style=args.style,
            input_path=args.input_path or None,
            mock=not args.real,
            max_cost=args.max_cost,
            outputs_dir=args.out_dir or None,
            runs_root=args.runs_dir or None,
            plan_only=args.plan_only,
            use_history=not args.no_dedupe,
            aspect=args.aspect,
            shots=args.shots,
        )
    except BriefError as exc:
        print(f"自动创作失败：{exc}")
        return 1
    except Exception as exc:
        print(f"自动创作失败：{exc}")
        return 1

    print(format_plan(manifest) if args.plan_only else format_manifest(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
