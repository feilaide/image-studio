"""A0-3 评分：把人工盲评 CSV 折成加权分，按通过线判定并写 scores.json。"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:  # 作为包导入（python -m unittest / from eval.score import）
    from eval.runner import EvalError
except ImportError:  # 作为脚本运行（py -3.13 eval/score.py）
    from runner import EvalError

WEIGHTS = {
    "subject": 0.30,
    "style": 0.25,
    "clean": 0.20,
    "composition": 0.15,
    "intent": 0.10,
}
PASS_LINE = 3.5


def weighted_score(scores: dict) -> float:
    """五维加权分，保留 2 位；缺维度或越界抛 EvalError。"""
    total = 0.0
    for dimension, weight in WEIGHTS.items():
        if dimension not in scores or scores[dimension] is None:
            raise EvalError(f"缺少评分维度：{dimension}")
        try:
            value = float(scores[dimension])
        except (TypeError, ValueError):
            raise EvalError(f"评分维度 {dimension} 不是数字：{scores[dimension]}")
        if value < 1 or value > 5:
            raise EvalError(f"评分维度 {dimension} 超出 1-5：{value}")
        total += weight * value
    return round(total, 2)


def verdict(scores: dict, hard_fails: list[str]) -> dict:
    """返回 {score, passed, reasons}；有硬失败直接不通过。"""
    score = weighted_score(scores)
    failures = [str(item).strip() for item in (hard_fails or []) if str(item).strip()]
    reasons = []
    if failures:
        reasons.append("硬失败：" + "、".join(failures))
    if score < PASS_LINE:
        reasons.append(f"加权 {score} 低于通过线 {PASS_LINE}")
    return {"score": score, "passed": not failures and score >= PASS_LINE, "reasons": reasons}


def parse_scores_csv(path: str | Path) -> dict[str, dict]:
    """读评分模板：空分数为 None，hard_fail 用分号分隔。"""
    source = Path(path)
    if not source.is_file():
        raise EvalError(f"评分文件不存在：{source}")
    text = source.read_text(encoding="utf-8-sig")
    rows: dict[str, dict] = {}
    for row in csv.DictReader(io.StringIO(text)):
        case_id = (row.get("case_id") or "").strip()
        if not case_id:
            continue
        scores: dict[str, float | None] = {}
        for dimension in WEIGHTS:
            raw = (row.get(dimension) or "").strip()
            if raw == "":
                scores[dimension] = None
            else:
                try:
                    scores[dimension] = float(raw)
                except ValueError:
                    raise EvalError(f"案例 {case_id} 的 {dimension} 不是数字：{raw}")
        raw_fails = (row.get("hard_fail") or "").replace("；", ";")
        rows[case_id] = {
            "scores": scores,
            "hard_fails": [item.strip() for item in raw_fails.split(";") if item.strip()],
            "note": (row.get("note") or "").strip(),
        }
    return rows


def _latest_report() -> Path | None:
    root = Path(__file__).parent / "report"
    if not root.is_dir():
        return None
    folders = sorted((p for p in root.iterdir() if (p / "report.json").is_file()), reverse=True)
    return folders[0] / "report.json" if folders else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A0-3 评分（CSV → 加权分 → scores.json）")
    parser.add_argument("--scores", default=str(Path(__file__).parent / "scores_template.csv"))
    parser.add_argument("--report", default=None, help="report.json；缺省取最新一份")
    args = parser.parse_args(argv)

    report_path = Path(args.report) if args.report else _latest_report()
    if report_path is None or not report_path.is_file():
        print("找不到 report.json，先跑 eval/runner.py --mock")
        return 1

    try:
        rows = parse_scores_csv(args.scores)
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (EvalError, OSError, json.JSONDecodeError) as exc:
        print(f"评分失败：{exc}")
        return 1

    results = []
    for case in report.get("cases", []):
        case_id = case.get("id", "")
        entry = rows.get(case_id)
        if entry is None or all(value is None for value in entry["scores"].values()):
            print(f"{case_id}: 未评分")
            results.append({"id": case_id, "scored": False, "note": (entry or {}).get("note", "")})
            continue
        outcome = verdict(entry["scores"], entry["hard_fails"])
        flag = "通过" if outcome["passed"] else "未通过"
        reason = "；".join(outcome["reasons"]) or "无"
        print(f"{case_id}: {outcome['score']} 分，{flag}（{reason}）")
        results.append({
            "id": case_id,
            "scored": True,
            "score": outcome["score"],
            "passed": outcome["passed"],
            "reasons": outcome["reasons"],
            "hard_fails": entry["hard_fails"],
            "note": entry["note"],
        })

    scored = [item for item in results if item.get("scored")]
    payload = {
        "report": str(report_path),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "summary": {
            "total": len(results),
            "scored": len(scored),
            "passed": sum(1 for item in scored if item.get("passed")),
            "pass_rate": (round(sum(1 for item in scored if item.get("passed")) / len(scored), 2)
                          if scored else 0.0),
        },
        "cases": results,
    }
    out_path = report_path.parent / "scores.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"scores.json: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
