"""116 号：创作 Agent 三例评测固化（eval/agent_cases.json → 对话链路 → 自动核对 → report）。

默认 mock（规则版 intent / 本地梗卡 / 规则版分镜 / 占位图），不出网不花钱；
--real 必须同时给 --allow-real-api 且环境变量 EVAL_ALLOW_REAL=1（与 eval/runner.py 同口径）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

CASES_PATH = Path(__file__).parent / "agent_cases.json"
OUTPUTS_ROOT = Path(__file__).parent / "outputs"
REPORT_ROOT = Path(__file__).parent / "report"

from agent import director, researcher, ui  # noqa: E402
from agent.brief import normalize_aspect  # noqa: E402
from agent.runtime import AgentRuntime  # noqa: E402


class AgentEvalError(Exception):
    """评测数据异常，消息为中文。"""


def load_agent_cases(path=CASES_PATH) -> list[dict]:
    """读并校验三例；任何一条不合规都抛 AgentEvalError。"""
    target = Path(path)
    if not target.is_file():
        raise AgentEvalError(f"找不到案例文件：{target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AgentEvalError(f"案例文件不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise AgentEvalError("案例文件顶层必须是对象")

    if data.get("schema_version") != 1:
        raise AgentEvalError("schema_version 必须是 1")

    cases = data.get("cases")
    if not isinstance(cases, list) or len(cases) != 3:
        raise AgentEvalError("cases 必须正好 3 条")

    known = {str(item.get("id") or "") for item in researcher.load_lore()}
    seen: set[str] = set()
    for position, case in enumerate(cases, start=1):
        if not isinstance(case, dict):
            raise AgentEvalError(f"第 {position} 条案例必须是对象")
        for key in ("id", "title", "goal", "shots", "aspect", "lore_id"):
            if key not in case:
                raise AgentEvalError(f"第 {position} 条案例缺字段：{key}")
        case_id = str(case.get("id") or "").strip()
        if not case_id:
            raise AgentEvalError(f"第 {position} 条案例 id 为空")
        if case_id in seen:
            raise AgentEvalError(f"案例 id 重复：{case_id}")
        seen.add(case_id)
        if not str(case.get("goal") or "").strip():
            raise AgentEvalError(f"案例 {case_id} 的 goal 为空")
        shots = case.get("shots")
        if not isinstance(shots, int) or isinstance(shots, bool) or not (1 <= shots <= 4):
            raise AgentEvalError(f"案例 {case_id} 的 shots 必须是 1~4 的整数")
        aspect = case.get("aspect")
        if not isinstance(aspect, str):
            raise AgentEvalError(f"案例 {case_id} 的 aspect 必须是字符串")
        if aspect and normalize_aspect(aspect) != aspect:
            raise AgentEvalError(f"案例 {case_id} 的 aspect 不合法：{aspect}")
        if str(case.get("lore_id") or "") not in known:
            raise AgentEvalError(f"案例 {case_id} 的 lore_id 不在梗库里：{case.get('lore_id')}")
        terms = case.get("plan_terms")
        if terms is not None and (
            not isinstance(terms, list) or not all(isinstance(t, str) for t in terms)
        ):
            raise AgentEvalError(f"案例 {case_id} 的 plan_terms 必须是字符串列表")
    return [dict(case) for case in cases]


def _check(name: str, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def check_case(case, *, mock=True, outputs_root=None, runs_root=None, chat_fn=None) -> dict:
    """跑一条案例的对话链路并逐项核对；单条炸了不拖垮整个 eval。"""
    goal = str(case.get("goal") or "")
    work = Path(outputs_root) if outputs_root else (OUTPUTS_ROOT / "agent_tmp")
    out_dir = work / str(case["id"])
    run_base = (Path(runs_root) if runs_root else (work / "_runs")) / str(case["id"])

    checks: list[dict] = []
    finals: list[str] = []
    plan_text = ""
    brief_info = {"scenario": "", "aspect": "", "shots": 0, "lore_id": "", "caption": ""}
    error = ""
    try:
        intent = director.parse_intent(goal, mock=mock, chat_fn=chat_fn)
        brief = ui._brief_from_intent(intent, "", mock=mock)
        runtime = AgentRuntime(
            runs_root=str(run_base), outputs_dir=str(out_dir), mock=bool(mock)
        )
        card = runtime.prepare(brief)
        plan_text = ui.format_plan(card)
        summary = runtime.run()
        finals = [str(p) for p in (summary.get("finals") or []) if str(p)] or (
            [str(summary["final"])] if summary.get("final") else []
        )

        lore_id = str(((brief.extra or {}).get("lore") or {}).get("id") or "")
        shot_list = [dict(s) for s in (brief.shots or []) if isinstance(s, dict)]
        actual_shots = len(shot_list) if len(shot_list) >= 2 else 1
        group = len(shot_list) >= 2
        want_shots = int(case["shots"])
        brief_info = {
            "scenario": brief.scenario,
            "aspect": str(brief.aspect or ""),
            "shots": actual_shots,
            "lore_id": lore_id,
            "caption": str(brief.caption or ""),
        }
        error = str(summary.get("error") or "")

        checks.append(
            _check("action_create", intent.action == "create", f"action={intent.action}")
        )
        checks.append(
            _check(
                "shots",
                actual_shots == want_shots,
                f"期望 {want_shots} 张，实际 {actual_shots} 张",
            )
        )
        want_aspect = str(case["aspect"] or "")
        if not want_aspect:
            checks.append(_check("aspect", True, "不限定"))
        else:
            got = str(brief.aspect or "")
            checks.append(_check("aspect", got == want_aspect, f"期望 {want_aspect}，实际 {got}"))

        checks.append(
            _check(
                "lore",
                lore_id == str(case["lore_id"]),
                f"期望 {case['lore_id']}，实际 {lore_id or '无'}",
            )
        )

        if case.get("want_caption"):
            if group:
                missing = [
                    str(s.get("title") or idx + 1)
                    for idx, s in enumerate(shot_list)
                    if not str(s.get("caption") or "").strip()
                ]
                checks.append(
                    _check(
                        "caption",
                        not missing,
                        "每张都有字幕" if not missing else f"缺字幕：{'、'.join(missing)}",
                    )
                )
            else:
                caption = str(brief.caption or "").strip()
                checks.append(
                    _check("caption", bool(caption), caption or "单张没有字幕")
                )
        else:
            checks.append(_check("caption", True, "不要求字幕"))

        terms = [str(t) for t in (case.get("plan_terms") or [])]
        if terms:
            absent = [t for t in terms if t not in plan_text]
            checks.append(
                _check(
                    "plan_terms",
                    not absent,
                    "计划卡都提到了" if not absent else f"计划卡缺：{'、'.join(absent)}",
                )
            )
        else:
            checks.append(_check("plan_terms", True, "不限定"))

        exists = [Path(p).is_file() for p in finals]
        checks.append(
            _check(
                "run_done",
                summary.get("status") == "done"
                and len(finals) == want_shots
                and all(exists),
                f"status={summary.get('status')}，成品 {len(finals)}/{want_shots} 张"
                + ("" if all(exists) else "（有文件不存在）"),
            )
        )
    except Exception as exc:  # 单条炸了也要出报告
        checks.append(_check("exception", False, str(exc)))
        error = error or str(exc)

    return {
        "id": str(case.get("id") or ""),
        "title": str(case.get("title") or ""),
        "goal": goal,
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "brief": brief_info,
        "finals": finals,
        "plan_text": plan_text,
        "error": error,
    }


def _render_md(report: dict) -> str:
    stamp = report.get("created_at", "")
    try:
        shown = datetime.fromisoformat(stamp).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        shown = stamp
    mode = "演练" if report.get("mock") else "真实"
    lines = [
        f"# 创作 Agent 三例 eval（{mode} · {shown}）",
        "",
        "| 案例 | 结果 | 张数 | 画幅 | 梗卡 | 字幕 | 说明 |",
        "|---|---|---|---|---|---|---|",
    ]
    for case in report.get("cases") or []:
        brief = case.get("brief") or {}
        shots = int(brief.get("shots") or 0)
        caption = str(brief.get("caption") or "")
        if shots >= 2:
            caption = "每张有字幕"
        elif not caption:
            caption = "—"
        lines.append(
            "| {title} | {result} | {shots} | {aspect} | {lore} | {caption} | {note} |".format(
                title=case.get("title") or case.get("id") or "",
                result="✅ 通过" if case.get("ok") else "❌ 未过",
                shots=shots,
                aspect=brief.get("aspect") or "默认",
                lore=brief.get("lore_id") or "—",
                caption=caption,
                note=case.get("error") or "",
            )
        )
    totals = report.get("totals") or {}
    lines.append("")
    lines.append(
        "总结果：{passed}/{total} 通过（{mode}模式，mock 只证明链路和核对项，不代表画质）".format(
            passed=totals.get("passed", 0),
            total=totals.get("total", 0),
            mode="演练" if report.get("mock") else "真实",
        )
    )
    failures = [
        (case, item)
        for case in (report.get("cases") or [])
        if not case.get("ok")
        for item in (case.get("checks") or [])
        if not item.get("ok")
    ]
    if failures:
        lines.append("")
        lines.append("## 失败明细")
        for case, item in failures:
            lines.append(
                f"- {case.get('id')}: {item.get('name')} — {item.get('detail') or '未给出原因'}"
            )
    lines.append("")
    return "\n".join(lines)


def run_eval(
    *,
    mock=True,
    case_id=None,
    outputs_root=None,
    report_root=None,
    chat_fn=None,
    write=True,
) -> dict:
    """跑（全部或指定）案例，汇总 report；write=True 时落 report.json / report.md。"""
    cases = load_agent_cases()
    picked = cases
    if case_id:
        picked = [case for case in cases if case.get("id") == case_id]
        if not picked:
            raise AgentEvalError(f"没有这个案例：{case_id}")

    run_id = f"agent_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    out_root = Path(outputs_root) if outputs_root else OUTPUTS_ROOT
    rows = [
        check_case(
            case,
            mock=mock,
            outputs_root=out_root / run_id,
            runs_root=out_root / run_id / "_runs",
            chat_fn=chat_fn,
        )
        for case in picked
    ]
    passed = sum(1 for row in rows if row["ok"])
    report = {
        "run_id": run_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "mock": bool(mock),
        "totals": {"total": len(rows), "passed": passed, "failed": len(rows) - passed},
        "cases": rows,
    }
    if write:
        target = Path(report_root) if report_root else REPORT_ROOT
        folder = target / run_id
        folder.mkdir(parents=True, exist_ok=True)
        json_path = folder / "report.json"
        md_path = folder / "report.md"
        json_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        md_path.write_text(_render_md(report), encoding="utf-8")
        report["report_path"] = str(json_path)
        report["report_md"] = str(md_path)
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="创作 Agent 三例评测（默认演练）")
    parser.add_argument("--mock", action="store_true", help="演练模式（默认）")
    parser.add_argument("--real", action="store_true", help="真实出图（需 --allow-real-api 与 EVAL_ALLOW_REAL=1）")
    parser.add_argument("--allow-real-api", action="store_true", help="确认允许真实调用 API")
    parser.add_argument("--case", default="", help="只跑某一条（案例 id）")
    parser.add_argument("--out-root", dest="out_root", default="")
    parser.add_argument("--report-root", dest="report_root", default="")
    args = parser.parse_args(argv)

    if args.real:
        if not (args.allow_real_api and os.getenv("EVAL_ALLOW_REAL") == "1"):
            print("真实跑需要 --allow-real-api 且设置环境变量 EVAL_ALLOW_REAL=1")
            return 2

    try:
        report = run_eval(
            mock=not args.real,
            case_id=args.case or None,
            outputs_root=args.out_root or None,
            report_root=args.report_root or None,
        )
    except AgentEvalError as exc:
        print(f"❌ {exc}")
        return 1

    for case in report["cases"]:
        mark = "✅" if case["ok"] else "❌"
        print(f"{mark} {case['id']} · {case.get('title') or ''}")
        for item in case["checks"]:
            if not item["ok"]:
                print(f"    - {item['name']}：{item['detail']}")
    totals = report["totals"]
    print(f"总结果：{totals['passed']}/{totals['total']} 通过")
    if report.get("report_path"):
        print(f"报告：{report['report_path']}")
    return 0 if totals["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
