"""122 号：生图模型同题横评（默认 dry-run；真跑必须 --real --allow-real-api + EVAL_ALLOW_REAL=1）。

边界：
- 默认不发任何网络请求，只打印「用例 × 模型 × 是否带参考图 × 预估费用」；
- 真跑只比模型：不经过 planner / runtime，直接 gateway.generate(task="image.create", model=…);
- 不写仓库 runs/：真跑的 run 目录落在 <out-root>/_runs 下；
- 单格失败不拖垮整轮，报告逐行记 error。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent import policy
from PIL import Image

# 参考图目录（本机有就带，不在也不报错）
CHARACTERS_DIR = PROJECT_ROOT / "characters"

SIZE = "2K"
TASK = "image.create"

CASES: list[dict] = [
    {
        "id": "roast_zhugeqing",
        "prompt": (
            "吐槽讽刺向梗图：异人之下手游 诸葛青（蓝发、白衬衫、黑背带裤、眯眼笑）被玩家吐槽超模——"
            "火球和风绳两个技能 CD 极短、对手被打到专门跪着，画面讽刺他一脸欠揍的得意、对手跪地、"
            "玩家画圈圈诅咒，夸张颜艺崩坏喜感，禁止画成帅气海报"
        ),
        "ref": "诸葛青.jpg",
    },
    {
        "id": "cute_yinyue",
        "prompt": (
            "凡人修仙传 银月（银发狐耳、白裙红腰带、毛领），清爽元气仰脸笑、好奇张望的小动作，"
            "可爱调味；不要坏笑/偷瞄/阴险表情"
        ),
        "ref": "银月.jpg",
    },
    {
        "id": "thanos_street",
        "prompt": (
            "深夜烤串摊霓虹灯下，灭霸戴一次性围兜举超大扎啤杯狂笑，泡沫溢到紫色下巴，"
            "小浣熊拿烤串一脸得意"
        ),
        "ref": "",
    },
    {
        "id": "hud_icons",
        "prompt": (
            "手机游戏 HUD 风格方形技能图标两个（带描边边框）：图标一画橙红火球、图标二画青色绳圈，"
            "悬浮在蓝发白衬衫青年两侧，CG 原画质感"
        ),
        "ref": "诸葛青.jpg",
    },
]

CASE_IDS = [case["id"] for case in CASES]
IMAGE_MODELS = [model_id for model_id, spec in policy.MODELS.items() if spec.kind == "image"]


class CompareError(Exception):
    """参数/用法错误，消息为中文。"""


def parse_models(text: str | None) -> list[str]:
    """解析 --models；缺省 = 环境变量齐全的生图模型，一个都没有时退回全部生图模型（方便 dry-run 预估）。"""
    raw = str(text or "").strip()
    if not raw:
        available = policy.available_models()
        picked = [model_id for model_id in IMAGE_MODELS if model_id in available]
        return picked or list(IMAGE_MODELS)
    picked = [item.strip() for item in raw.split(",") if item.strip()]
    unknown = [item for item in picked if item not in policy.MODELS]
    if unknown:
        raise CompareError(
            f"未注册的模型：{'、'.join(unknown)}（可选：{'、'.join(IMAGE_MODELS)}）"
        )
    not_image = [item for item in picked if policy.MODELS[item].kind != "image"]
    if not_image:
        raise CompareError(f"这些模型不生成图片：{'、'.join(not_image)}（只能测生图模型）")
    return picked


def parse_cases(text: str | None) -> list[str]:
    """解析 --cases；缺省 = 全部固定用例。"""
    raw = str(text or "").strip()
    if not raw:
        return list(CASE_IDS)
    picked = [item.strip() for item in raw.split(",") if item.strip()]
    unknown = [item for item in picked if item not in CASE_IDS]
    if unknown:
        raise CompareError(f"未知用例：{'、'.join(unknown)}（可选：{'、'.join(CASE_IDS)}）")
    return picked


def get_case(case_id: str) -> dict:
    for case in CASES:
        if case["id"] == case_id:
            return case
    raise CompareError(f"未知用例：{case_id}")


def case_refs(case: dict) -> list[Path]:
    """用例的参考图路径：文件存在才返回，缺失时按纯文字跑。"""
    name = str(case.get("ref") or "").strip()
    if not name:
        return []
    path = CHARACTERS_DIR / Path(name).name
    return [path] if path.is_file() else []


def plan_rows(models: list[str], cases: list[str]) -> list[dict]:
    """用例 × 模型 的预估行（dry-run 与真跑共用）。"""
    rows: list[dict] = []
    for model_id in models:
        spec = policy.MODELS[model_id]
        for case_id in cases:
            case = get_case(case_id)
            refs = case_refs(case)
            skipped = ""
            if refs and spec.max_refs <= 0:
                skipped = "不支持参考图"
            rows.append(
                {
                    "model": model_id,
                    "case": case_id,
                    "refs": min(len(refs), spec.max_refs) if spec.max_refs > 0 else 0,
                    "skipped": skipped,
                    "cost_cny": 0.0 if skipped else float(spec.unit_cost_cny),
                }
            )
    return rows


def print_dry_run(rows: list[dict]) -> None:
    total = 0.0
    count = 0
    for row in rows:
        if row["skipped"]:
            print(f"{row['model']} · {row['case']} · 跳过（{row['skipped']}）")
            continue
        total += row["cost_cny"]
        count += 1
        print(
            f"{row['model']} · {row['case']} · 参考图 {row['refs']} 张 · "
            f"¥{row['cost_cny']:.2f}"
        )
    print(f"预估 ¥{total:.2f}（{count} 张；dry-run 未发请求）")


def real_guard(args) -> str:
    """真跑门禁：--allow-real-api + EVAL_ALLOW_REAL=1 两个都要有。"""
    if not getattr(args, "real", False):
        return ""
    if not getattr(args, "allow_real_api", False):
        return "--real 必须同时带 --allow-real-api（防止误烧钱）"
    if str(os.getenv("EVAL_ALLOW_REAL") or "").strip() != "1":
        return "真跑需要环境变量 EVAL_ALLOW_REAL=1（防止误跑）"
    return ""


def _default_roots() -> tuple[Path, Path]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return (
        PROJECT_ROOT / "eval" / "outputs" / f"model_ab_{stamp}",
        PROJECT_ROOT / "eval" / "report" / f"model_ab_{stamp}",
    )


def run_real(models: list[str], cases: list[str], out_root: Path, report_root: Path) -> dict:
    """真跑：逐格调 gateway.generate，单格异常只记 error。"""
    from modules import gateway

    out_root = Path(out_root)
    report_root = Path(report_root)
    out_root.mkdir(parents=True, exist_ok=True)
    report_root.mkdir(parents=True, exist_ok=True)

    cells = len(models) * len(cases)
    budget_cost = sum(policy.MODELS[m].unit_cost_cny for m in models for _ in cases) + 1.0
    ctx = gateway.new_run(
        "model_compare",
        max_images=cells + 1,
        max_cost_cny=budget_cost,
        max_seconds=max(600, cells * 120),
        mock=False,
        runs_root=out_root / "_runs",
    )

    rows: list[dict] = []
    for model_id in models:
        spec = policy.MODELS[model_id]
        folder = out_root / model_id
        folder.mkdir(parents=True, exist_ok=True)
        for case_id in cases:
            case = get_case(case_id)
            refs = case_refs(case)
            if refs and spec.max_refs <= 0:
                rows.append(
                    {
                        "model": model_id,
                        "case": case_id,
                        "status": "skipped",
                        "file": "",
                        "size": "",
                        "seconds": 0.0,
                        "cost_cny": 0.0,
                        "error": "不支持参考图",
                    }
                )
                continue
            picked = [ref for ref in refs][: spec.max_refs] if spec.max_refs > 0 else []
            images = None
            if picked:
                images = [Image.open(ref).convert("RGB") for ref in picked]
            started = time.time()
            try:
                image = gateway.generate(
                    ctx, case["prompt"], refs=images, size=SIZE, task=TASK, model=model_id
                )
                path = folder / f"{case_id}.jpg"
                image.convert("RGB").save(path, quality=95)
                with Image.open(path) as saved:
                    width, height = saved.size
                rows.append(
                    {
                        "model": model_id,
                        "case": case_id,
                        "status": "ok",
                        "file": str(path),
                        "size": f"{width}x{height}",
                        "seconds": round(time.time() - started, 2),
                        "cost_cny": float(spec.unit_cost_cny),
                        "error": "",
                    }
                )
            except Exception as exc:  # 单格失败不拖垮整轮
                rows.append(
                    {
                        "model": model_id,
                        "case": case_id,
                        "status": "failed",
                        "file": "",
                        "size": "",
                        "seconds": round(time.time() - started, 2),
                        "cost_cny": 0.0,
                        "error": str(exc),
                    }
                )

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "task": TASK,
        "size": SIZE,
        "models": list(models),
        "cases": list(cases),
        "rows": rows,
        "totals": {
            "ok": sum(1 for row in rows if row["status"] == "ok"),
            "failed": sum(1 for row in rows if row["status"] == "failed"),
            "skipped": sum(1 for row in rows if row["status"] == "skipped"),
            "cost_cny": round(sum(row["cost_cny"] for row in rows), 2),
        },
    }
    save_report(report, report_root)
    return report


def save_report(report: dict, report_root: Path) -> None:
    """写 report.json + report.md（表：模型｜用例｜结果｜文件｜尺寸｜耗时 s｜单价估算｜error）。"""
    report_root = Path(report_root)
    report_root.mkdir(parents=True, exist_ok=True)
    (report_root / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 生图模型同题横评",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 任务：{report['task']} / 尺寸：{report['size']}",
        f"- 成功 {report['totals']['ok']} / 失败 {report['totals']['failed']} / "
        f"跳过 {report['totals']['skipped']}，估算 ¥{report['totals']['cost_cny']:.2f}",
        "",
        "| 模型 | 用例 | 结果 | 文件 | 尺寸 | 耗时 s | 单价 | error |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["rows"]:
        name = Path(row["file"]).name if row["file"] else "—"
        lines.append(
            f"| {row['model']} | {row['case']} | {row['status']} | {name} | "
            f"{row['size'] or '—'} | {row['seconds']} | ¥{row['cost_cny']:.2f} | "
            f"{row['error'] or '—'} |"
        )
    (report_root / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="model_compare",
        description="生图模型同题横评：默认 dry-run，只打印预估；真跑需 --real + --allow-real-api + EVAL_ALLOW_REAL=1",
    )
    parser.add_argument("--models", default="", help="逗号分隔的模型 id，默认=环境变量齐全的生图模型")
    parser.add_argument("--cases", default="", help="逗号分隔的用例 id，默认=全部固定用例")
    parser.add_argument("--real", action="store_true", help="真跑（会真实调用生图接口）")
    parser.add_argument("--allow-real-api", action="store_true", help="真跑二次确认开关")
    parser.add_argument("--out-root", default="", help="成品目录，默认 eval/outputs/model_ab_<ts>")
    parser.add_argument("--report-root", default="", help="报告目录，默认 eval/report/model_ab_<ts>")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        models = parse_models(args.models)
        cases = parse_cases(args.cases)
    except CompareError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    rows = plan_rows(models, cases)
    if not args.real:
        print_dry_run(rows)
        return 0

    blocked = real_guard(args)
    if blocked:
        print(f"已拒绝真跑：{blocked}", file=sys.stderr)
        return 2

    default_out, default_report = _default_roots()
    out_root = Path(args.out_root) if args.out_root else default_out
    report_root = Path(args.report_root) if args.report_root else default_report
    report = run_real(models, cases, out_root, report_root)
    totals = report["totals"]
    print(
        f"成功 {totals['ok']}/{len(report['rows'])} 张，估算 ¥{totals['cost_cny']:.2f}"
        f"（跳过 {totals['skipped']}，失败 {totals['failed']}）"
    )
    print(f"报告：{Path(report_root) / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
