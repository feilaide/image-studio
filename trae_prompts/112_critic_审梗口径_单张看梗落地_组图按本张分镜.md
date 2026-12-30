# 112 — critic 审梗口径：评审看到「梗要素卡」+ 组图逐张按「本张分镜」评

> 111 号验收时发现：`brief.extra["lore"]` 只有 promptsmith 在用，**critic 看不见梗**——真实模式下 VLM 评审不知道「画面要有：火球技能图标 / 风绳技能图标…」，也没口径判断「梗有没有落地」，只能给笼统的五维分。
> 同时如果直接把 lore 塞进评审提示，**组图**的每张都会拿整组 `must_include` 去评（例 2 每张都要出现血罗罩 + 银月 + 修士大军），必然误判 → 必须同时把组图评审改成「按本张分镜 + 本张字幕」评。
> 全部 mock / 离线单测，**不真调 API**。依赖 111 已验收（988 tests，`critic.py` 未被 111 改过）。

---

## 0. 事实锚点

- `agent/critic.py::build_review_messages(brief, image_path)`：依次拼 `任务：{brief_summary(brief)}`、`用户目标：{brief.goal or brief.extra.get('raw','')}`、`硬要求：…`、创意概念块（当 `brief.extra["concept"]` 有 title/hook/visual）、`后期字幕：…`（当 `brief.caption` 非空）、硬失败规则、渲染口径、评分维度（`RUBRIC_LINES` 五维）、硬失败可选值、JSON 示例。
- `agent/critic.py` 没有读 `brief.extra["lore"]`；没有 `_lore` helper（`promptsmith._lore` 是 111 号写的，别跨模块 import，critic 自己写一份）。
- `agent/runtime.py::_handle_series`（733 行起）：循环里 `verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)`（797 行）——**传的是整组 `brief`**，评审不知道这一张的分镜 `visual` 与字幕 `caption`。
- `_handle_series` 里每张的 `visual = str(shot.get("visual") or "").strip()`、`caption = str(shot.get("caption") or "").strip()` 在调用 critic 之前都算好了；`Brief.from_dict(brief.to_dict())` 是现成的克隆方式（754 行 `sub` 就这么来的）。
- `agent/runtime.py::AgentRuntime.__init__` 接受 `reviewer=`（测试可注入假评审收集 `brief`）。
- `agent/contracts.py::Brief` 字段含 `goal / caption / caption_style / wants_text / extra`。

---

## 1. `agent/critic.py`：`_lore` / `_shot` 两个 helper

```python
def _lore(brief) -> dict:
    """112 号：取 brief.extra["lore"] 梗要素卡（缺/空壳 → {}）。"""
    extra = getattr(brief, "extra", {}) or {}
    lore = extra.get("lore") if isinstance(extra, dict) else None
    if not isinstance(lore, dict):
        return {}
    data = {
        "title": str(lore.get("title") or "").strip(),
        "gist": str(lore.get("gist") or "").strip(),
        "points": [str(x).strip() for x in (lore.get("points") or []) if str(x).strip()],
        "must_include": [str(x).strip() for x in (lore.get("must_include") or []) if str(x).strip()],
        "captions": [str(x).strip() for x in (lore.get("captions") or []) if str(x).strip()],
    }
    if not any(data.values()):
        return {}
    return data


def _shot(brief) -> dict:
    """112 号：组图逐张评审时 brief.extra["shot"] 里带的本张分镜（没有/空 → {}）。"""
    extra = getattr(brief, "extra", {}) or {}
    shot = extra.get("shot") if isinstance(extra, dict) else None
    if not isinstance(shot, dict):
        return {}
    data = {
        "index": int(shot.get("index") or 0),
        "total": int(shot.get("total") or 0),
        "title": str(shot.get("title") or "").strip(),
        "visual": str(shot.get("visual") or "").strip(),
        "caption": str(shot.get("caption") or "").strip(),
    }
    if not (data["index"] or data["title"] or data["visual"]):
        return {}
    return data
```

## 2. `build_review_messages`：分镜块 + 梗要素卡块（**只在有 lore / 有 shot 时追加**，没有时输出与现在一字不差）

位置：**「创意概念」块之后、「后期字幕」块之前**。

### 2.1 `shot` 非空时（组图逐张）

```python
shot = _shot(brief)
if shot:
    where = f"第 {shot['index']}/{shot['total']} 张"
    title = f"「{shot['title']}」" if shot["title"] else ""
    lines.append(f"本张是组图中的{where}{title}：本张要画的是——{shot['visual']}")
    lines.append(
        "组图评审口径：只评这一张——按「本张要画的是什么」和本张字幕评画面是否成立、风格是否统一、能不能看懂在讲什么；"
        "整组的梗由各张分镜 + 字幕分担，不要要求所有梗要素都出现在同一张里。"
    )
```

### 2.2 `lore` 非空时（单张 / 组图都出）

```python
lore = _lore(brief)
if lore:
    head = f"梗要素卡：《{lore['title']}》" if lore["title"] else "梗要素卡"
    if lore["gist"]:
        head += f"—— {lore['gist']}"
    lines.append(head)
    if lore["points"]:
        lines.append("梗要点：" + "；".join(lore["points"][:2]))
    if lore["must_include"]:
        lines.append("画面要有：" + "、".join(lore["must_include"][:4]))
    if lore["captions"]:
        lines.append("字幕备选：" + " / ".join(lore["captions"][:3]))
    if shot:
        lines.append(
            "梗落地口径（组图）：看本张有没有把梗的至少 1 个主要元素画出来、能不能联想到这个梗；"
            "一个都没有、也看不出梗 → intent 只能给 1~2 分，reasons 点名缺了哪个元素，suggestions 写下一轮本张怎么补；"
            "梗落地且画面过得去 → intent 给 4~5 分。"
        )
    else:
        lines.append(
            "梗落地口径：这张图的核心是「梗」——先看「画面要有」里出现了几个（一半以上才算落地），"
            "再看画面能不能让人一眼联想到这个梗、和字幕是否互补；梗完全没落地 → intent 只能给 1~2 分，"
            "reasons 点名缺了哪个元素，suggestions 写下一轮怎么补；梗落地且画面过得去 → intent 给 4~5 分。"
        )
```

口径说明：**不改** `RUBRIC_LINES` / `WEIGHTS` / `PASS_LINE`（回归零风险）；`intent` 维度本身就在五维里（权重 0.10），梗落地差时 intent 1~2 分会把加权分拉下来，且 reasons/suggestions 会点名缺什么——重试提示（`retry_note`）自动受益。`hard_fails` 规则不动（梗没落地是质量问题，填在 scores/reasons 里，不是硬失败）。

## 3. `agent/runtime.py::_handle_series`：逐张评审改传「本张分镜 brief」

循环里把 `verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)` 换成：

```python
shot_brief = Brief.from_dict(brief.to_dict())
base_goal = str(brief.goal or "").strip() or str((brief.extra or {}).get("raw") or "").strip()
shot_title = str(shot.get("title") or "").strip()
shot_brief.goal = f"{base_goal}；本张分镜：{shot_title}——{visual}".strip("；")
shot_brief.caption = caption
shot_brief.caption_style = str(shot.get("caption_style") or "subtitle")
shot_brief.wants_text = bool(caption)
shot_extra = {k: v for k, v in (brief.extra or {}).items() if k != "concept"}
shot_extra["shot"] = {
    "index": index,
    "total": len(shots),
    "title": shot_title,
    "visual": visual,
    "caption": caption,
}
shot_brief.extra = shot_extra
verdict = critic.evaluate(ctx, path, shot_brief, reviewer=self.reviewer)
```

要点：
- **整组 `brief` 本身不能被改**（`self.brief` 还要给 summary / plan_card 用）；
- `shot_brief.extra`：去掉 `concept`（整组概念），**保留 `lore`**（组图也要 2.1 的「梗落地口径（组图）」），新增 `shot`；
- 单张路径（`_handle_create` / `_handle_meme` / `_handle_style` 等）**一律不动**——它们的 brief 已带 `extra["lore"]`，靠 2.2 自动生效。

## 4. 验收（新增 `tests/test_critic_lore.py`，至少 8 条）

1. 单张带 lore（`researcher.research("诸葛青 异人之下", mock=True)` 塞进 `brief.extra["lore"]`）→ `build_review_messages` 的 user 同时含 `梗要素卡：《异人之下`、`画面要有：火球技能图标`、`梗落地口径`、`intent 只能给 1~2 分`，且**不含** `组图评审口径`、`本张是组图`。
2. 不带 lore 的 brief → user **不含** `梗要素卡` / `梗落地口径` / `组图评审口径`（回归：与 112 前输出一致）。
3. 带 `shot`（`{"index": 2, "total": 3, "title": "展开", "visual": "银月偷瞄，血罗罩压顶"}`）+ lore → user 含 `本张是组图中的第 2/3 张`、`分镜`（标题「展开」）、`银月偷瞄`、`组图评审口径`、`梗落地口径（组图）`，且**不含**单张口径的 `一半以上才算落地`；`后期字幕` 行按 `brief.caption` 照常出现。
4. 带 `shot` 不带 lore → 含 `本张是组图中的第 1/3 张` 与 `组图评审口径`，**不含** `梗落地口径`。
5. `_lore` / `_shot` 防御：`Brief(goal="x", extra=None)`、`extra={"lore": "坏数据"}`、`extra={"shot": ["不是dict"]}` → 都返回 `{}`，`build_review_messages` 不抛。
6. runtime 组图逐张评审：`AgentRuntime(runs_root=…, outputs_dir=…, mock=True, reviewer=fake)` 跑 2 张 shots（带 `caption`、`extra={"raw": "x", "extra_text": "x", "concept": {...}, "lore": {...}}`）→ fake 被调 2 次：第 1 次 `brief.extra["shot"]["index"] == 1`、第 2 次 `== 2`；`shot["total"] == 2`；`brief.caption` 分别等于两张分镜的字幕；`brief.extra` 里**没有** `concept`、**有** `lore`；`"本张分镜"` 在 `brief.goal` 里；`brief.caption_style == "subtitle"`。
7. 原 brief 不变：跑完组图后 `runtime.brief.caption == ""`、`runtime.brief.extra` 里仍有 `concept` 且**没有** `shot`。
8. 逐张失败只影响那一张：fake reviewer 在第 2 张返回 `CriticVerdict(passed=False)` → summary 的 attempts 里第 1 张 `passed=True`、第 2 张 `passed=False`；`finals` 仍是 2 张。
9. 全量单测全绿（除已知 `test_style_lab_mock`）；`trae_result.md` 写改动点、测试数。

## 5. 不要做的事

- 不改 `WEIGHTS` / `PASS_LINE` / `RUBRIC_LINES` / `HARD_LABELS` / `parse_verdict`；
- 不改 `promptsmith.py` / `researcher.py` / `series_director.py` / `planner.py` / `ui.py`；
- 不改单张路径（`_handle_create` / `_handle_meme` / `_handle_style` / `_handle_caption`）的评审调用；
- 不真调 API / 不出网；不 commit / 不 push。