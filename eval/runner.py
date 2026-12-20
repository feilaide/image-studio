"""A0-3 评测跑批：12 个固定案例 → eval/outputs/<run_id>/ → report.json + report.md。

本轮只跑 mock：不发真实请求，只证明案例齐、管子通、报告能出。
真实跑批需要 --real --allow-real-api 且环境变量 EVAL_ALLOW_REAL=1。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

CASES_PATH = Path(__file__).parent / "cases.json"

SCENARIOS = ("style.transfer", "workshop.compose")
HARD_REQUIREMENTS = (
    "no_face_change",
    "no_text",
    "keep_composition",
    "no_extra_limbs",
    "element_complete",
)
REQUIRED_FIELDS = ("id", "title", "scenario", "style", "mode", "hard_requirements")


class EvalError(Exception):
    """评测数据或跑批异常，消息为中文。"""


def case_inputs(case: dict) -> list[str]:
    if "inputs" in case:
        return [str(item) for item in case["inputs"]]
    return [str(case.get("input", ""))]


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    """读取并校验案例集：schema、条数、id 唯一、scenario、输入文件、硬要求。"""
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvalError(f"案例文件无法读取：{exc}")

    if data.get("schema_version") != 1:
        raise EvalError("cases.json 的 schema_version 必须为 1")

    cases = data.get("cases") or []
    if len(cases) != 12:
        raise EvalError(f"案例数量必须是 12，当前 {len(cases)}")

    seen: set[str] = set()
    for case in cases:
        case_id = case.get("id", "?")
        for field in REQUIRED_FIELDS:
            if field not in case:
                raise EvalError(f"案例 {case_id} 缺字段 {field}")
        if case["scenario"] not in SCENARIOS:
            raise EvalError(f"案例 {case_id} 的 scenario 非法：{case['scenario']}")
        if case_id in seen:
            raise EvalError(f"案例 id 重复：{case_id}")
        seen.add(case_id)
        for requirement in case["hard_requirements"]:
            if requirement not in HARD_REQUIREMENTS:
                raise EvalError(f"案例 {case_id} 的硬要求未定义：{requirement}")
        for rel_path in case_inputs(case):
            if not (BASE_DIR / rel_path).is_file():
                raise EvalError(f"案例 {case_id} 的输入文件不存在：{rel_path}")
        if case["scenario"] == "workshop.compose":
            case.setdefault("status", "planned")
    return cases


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(BASE_DIR).as_posix()
    except ValueError:
        return str(path.resolve())


def _write_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# A0-3 评测报告",
        "",
        f"- 创建时间：{report['created_at']}",
        f"- mock：{report['mock']}",
        f"- run_id：{report['run_id']}",
        "",
        "| 案例 | 状态 | 用时 | 输出尺寸 | 成本 | 备注 |",
        "|---|---|---|---|---|---|",
    ]
    for row in report["cases"]:
        remark = row.get("reason") or row.get("error") or ""
        lines.append(
            f"| {row['id']} · {row['title']} | {row['status']} | {row['seconds']:.2f}s | "
            f"{row['size'] or '-'} | ¥{row['cost_cny']:.2f} | {remark} |"
        )
    lines.append("")
    lines.append(
        f"总计：{summary['total']} 案例 / {summary['ok']} ok / "
        f"{summary['failed']} failed / {summary['skipped']} skipped"
    )
    return "\n".join(lines) + "\n"


def run_all(
    *,
    mock: bool = True,
    only: str | None = None,
    allow_real: bool = False,
    out_dir: Path | None = None,
) -> dict:
    """跑完选中的案例并落盘报告；单案例失败不中断整批。"""
    cases = load_cases()

    if not mock:
        if not allow_real:
            raise EvalError("真实跑批需要 allow_real=True")
        if os.getenv("EVAL_ALLOW_REAL") != "1":
            raise EvalError("真实跑批需要设置环境变量 EVAL_ALLOW_REAL=1")

    selected = [case for case in cases if only is None or case["id"] == only]
    if only is not None and not selected:
        raise EvalError(f"案例不存在：{only}")

    eval_dir = Path(__file__).parent
    if out_dir is None:
        outputs_root = eval_dir / "outputs"
        report_dir = eval_dir / "report" / datetime.now().strftime("%Y%m%d_%H%M%S")
        runs_root = None
    else:
        base = Path(out_dir)
        outputs_root = base / "outputs"
        report_dir = base
        runs_root = base / "runs"

    from modules import gateway

    run = gateway.new_run(
        "A0-3 评测（mock）" if mock else "A0-3 评测（real）",
        max_images=len(cases),
        max_cost_cny=2.0,
        max_seconds=1800,
        mock=mock,
        runs_root=runs_root,
    )

    from agent import tools
    from modules import style_lab

    rows: list[dict] = []
    for case in selected:
        case_id = case["id"]
        row = {
            "id": case_id,
            "title": case["title"],
            "status": "failed",
            "seconds": 0.0,
            "output": "",
            "size": "",
            "cost_cny": 0.0,
            "hard_requirements": list(case["hard_requirements"]),
            "error": "",
            "reason": "",
        }
        if case.get("status") == "planned" or case["scenario"] != "style.transfer":
            row["status"] = "skipped"
            row["reason"] = "能力未实现（planned）"
            rows.append(row)
            continue

        started = time.time()
        cost_before = float(run.budget.cost_used_cny)
        try:
            from PIL import Image

            image_path = BASE_DIR / case_inputs(case)[0]
            with Image.open(image_path) as handle:
                image = handle.convert("RGB").copy()

            style_prompt = style_lab.get_style_prompt(case["style"])
            style_refs = tools.style_refs(case["style"], 2)
            result = gateway.stylize(
                run,
                image,
                style_prompt,
                extra=case.get("extra", ""),
                mode=case.get("mode", "轻量"),
                style_refs=style_refs,
            )

            target_dir = outputs_root / run.run_id
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / f"{case_id}.jpg"
            result.convert("RGB").save(target, quality=92)

            row["status"] = "ok"
            row["output"] = _display_path(target)
            row["size"] = f"{result.width}×{result.height}"
        except Exception as exc:  # 单案例失败不中断
            row["status"] = "failed"
            row["error"] = str(exc)
        row["seconds"] = round(time.time() - started, 2)
        row["cost_cny"] = round(float(run.budget.cost_used_cny) - cost_before, 4)
        rows.append(row)

    summary = {
        "total": len(rows),
        "ok": sum(1 for row in rows if row["status"] == "ok"),
        "failed": sum(1 for row in rows if row["status"] == "failed"),
        "skipped": sum(1 for row in rows if row["status"] == "skipped"),
    }
    report = {
        "schema_version": 1,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "mock": bool(mock),
        "run_id": run.run_id,
        "summary": summary,
        "cases": rows,
    }

    report_dir.mkdir(parents=True, exist_ok=True)
    report_json = report_dir / "report.json"
    report_md = report_dir / "report.md"
    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report_md.write_text(_write_markdown(report), encoding="utf-8")

    result = dict(report)
    result["report_json"] = _display_path(report_json)
    result["report_md"] = _display_path(report_md)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A0-3 评测跑批（默认 mock）")
    parser.add_argument("--mock", action="store_true", help="mock 模式（默认）")
    parser.add_argument("--real", action="store_true", help="真实跑批（需 --allow-real-api）")
    parser.add_argument("--allow-real-api", action="store_true", help="确认允许真实 API 调用")
    parser.add_argument("--case", dest="only", default=None, help="只跑指定案例 id")
    parser.add_argument("--out", dest="out_dir", default=None, help="自定义输出目录")
    args = parser.parse_args(argv)

    use_mock = not args.real
    if args.real and not args.allow_real_api:
        print("拒绝：真实跑批需要同时给 --real 与 --allow-real-api")
        return 2

    try:
        report = run_all(
            mock=use_mock,
            only=args.only,
            allow_real=args.allow_real_api,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
    except EvalError as exc:
        print(f"评测失败：{exc}")
        return 1

    summary = report["summary"]
    print(
        f"{summary['total']} 案例 / {summary['ok']} ok / "
        f"{summary['failed']} failed / {summary['skipped']} skipped"
    )
    print(f"report.json: {report['report_json']}")
    print(f"report.md:   {report['report_md']}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
