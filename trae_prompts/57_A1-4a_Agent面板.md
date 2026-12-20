# A1-4a Agent 面板（纯 UI 模块，不接 app.py）

> 项目：Image Studio ｜ 根目录 `D:\项目\image-studio` ｜ Windows + Python 3.13
> 前置：A1-3 已验收（`AgentRuntime` 单任务闭环；全量 619 / 1 已知 error）。
> 本任务只做"能放进产品的 Agent 面板"：Gradio 组件 + 表单 → Brief + 计划卡/状态文案。
> **不改 `app.py`**，不改任何现有模块；A1-4b 再接线。

---

## 0. 为什么拆成两步

`app.py` 有 4052 行、三套导航、侧栏 JS 同步。把"新面板"和"接进主程序"放同一步，出问题很难定位。
本任务先把面板做成一个独立、可单测、可空跑的 `agent/ui.py`；A1-4b 只做 6 处接线和启动冒烟。

---

## 1. 目标（一句话）

`build_agent_tab()` 能在任意 `gr.Blocks()` 里生成一个完整的"创作 Agent"面板：上传图 → 选风格/强度/硬要求 → 生成计划 → 开始创作 → 展示每次尝试、成品、对照图；全部走 `AgentRuntime`，默认演练模式不出网。

---

## 2. 新文件：`agent/ui.py`

### 2.1 表单 → Brief

```python
class AgentUIError(ValueError): ...

HARD_OPTIONS = {
    "不改脸": "no_face_change",
    "不加字": "no_text",
    "保持构图": "keep_composition",
    "不出现多手多脚": "no_extra_limbs",
}

def build_brief_from_form(*, goal: str, style: str, mode: str,
                          hard_labels: list[str], extra: str,
                          max_images: int, input_path: str | None,
                          style_names: list[str] | None = None) -> Brief
```

规则：

- `input_path` 空 → `AgentUIError("请先上传一张原图")`；
- `goal` 为空时用 `f"把这张图改成{style}"`；`style` 也为空 → 报"请选择风格或写一句描述"；
- 用 `parse_brief(goal, inputs=[input_path], style_names=style_names)` 解析，然后：
  - **强制** `scenario="style"`（本面板只做整图风格化；合成/梗图留给后续入口）；
  - `style = style or brief.style`；`style_hint = style`；
  - `mode` 只接受 `"轻量" / "彻底"`，否则报错；
  - `hard_requirements` 按 `HARD_OPTIONS` 映射，去重，未知标签忽略；
  - `max_images` 转 int，交给 `validate_brief` 校验 1–4；
  - `extra_text = (extra or goal).strip()`；写回 `brief.extra = {"raw": goal, "extra_text": extra_text}`；
  - 最后 `validate_brief(brief)`，失败抛 `BriefError`（让调用方显示人话）。
- 不读风格库以外的文件；不生成图；不建 run。

### 2.2 文案

```python
def format_plan(card: dict) -> str
def format_summary(summary: dict) -> str
def format_meta(summary: dict) -> str
def gallery_paths(summary: dict) -> list[str]
```

`format_plan(card)` 输出 Markdown：

```text
**计划**：风格化｜风格：水彩｜轻量｜1 张输入｜预算 ¥1.00 / 2 张

1. 按「水彩」轻量渲染（1 张输入；补充：暖色胶片）
2. 检查硬要求（不改脸、不加字）
3. 保存成品（写入 outputs/）

**预估**：1 张 / ¥0.12 / 20–90 秒
**预算**：最多 2 张 / ¥1.00 / 180 秒
```

`format_summary(summary)` 输出 Markdown：

- 状态中文：`done=完成`、`failed=失败`、`paused=已暂停`、`cancelled=已取消`、`running=进行中`、其它原样；
- 完成：`**完成** · 生成 2 张 · 第 2 次通过（4.2 分） · 成品：agent_xxx.jpg`
- 演示模式：追加 `（演练模式：未做画面评审）`
- 失败：`**失败** · 评审未通过：不加字 · 已生成 2 张`
- 有 `error` 时追加一行 `> 错误：...`
- 不输出 HTML，不拼图片。

`format_meta(summary)`：`run_id · 图片 x 张 · ¥x.xx · 用时 x.x 秒 · 真实/演练`。

`gallery_paths(summary)`：按 `attempts` 顺序取 `image`，只保留真实存在的文件；没有就返回 `[]`。

### 2.3 面板

```python
_RUNTIMES: dict[str, AgentRuntime] = {}

def build_agent_tab() -> dict
```

必须在 `gr.Blocks()` 上下文内调用。布局建议：

- 左列（scale=4）：
  - `gr.Image(type="filepath", label="① 上传原图")`
  - `gr.Dropdown` 风格：`style_lab.list_styles()`，显示 `indented_name`，值为风格名，默认第一个；
  - `gr.Radio(["轻量", "彻底"], value="轻量", label="② 强度")`
  - `gr.CheckboxGroup(list(HARD_OPTIONS), value=["不改脸", "不加字"], label="③ 硬要求")`
  - `gr.Textbox(label="一句话描述（可选）", placeholder="把这张图改成水彩，暖色胶片、低饱和")`
  - `gr.Textbox(label="补充一句（可选）", placeholder="比如：不要背景文字、脸别变")`
  - `gr.Slider(1, 3, value=2, step=1, label="最多生成几张")`
  - `gr.Checkbox(value=True, label="演练模式（mock，不出网；取消勾选才真实调用）")`
  - 按钮行：`生成计划`（primary）、`开始创作`（primary）、`重置`（secondary）
- 右列（scale=7）：
  - `gr.Markdown` 计划卡（初始提示"先上传图片、选风格，然后点「生成计划」"）
  - `gr.Markdown` 状态（初始空）
  - `gr.Gallery(label="每次尝试", columns=3, height=260)`
  - `gr.Image(type="filepath", label="成品", interactive=False)`
  - `gr.Image(type="filepath", label="原图 / 成品对照", interactive=False)`
  - `gr.Markdown` 运行信息（初始空）

事件：

1. `生成计划`：
   - 读表单 → `build_brief_from_form`；
   - `runtime = AgentRuntime(mock=bool(mock_flag))`；
   - `card = runtime.prepare(brief)`；
   - 生成 `session_id = uuid4().hex`，把 runtime 放进 `_RUNTIMES`（**不要直接塞进 `gr.State`**：`AgentRuntime` 含 `threading.Lock`，不可 deepcopy）；
   - 返回 `(session_id, format_plan(card), "计划已生成，点「开始创作」", [], None, None, "")`；
   - 异常（`BriefError / PlannerError / AgentUIError`）→ `gr.Error(str(exc))`，不要静默。
2. `开始创作`：
   - 从 `_RUNTIMES` 取 runtime；session 为空/失效 → `gr.Error("请先生成计划")`；
   - `summary = runtime.run()`；
   - 返回 `(format_summary(summary), gallery_paths(summary), summary["final"] or None,
     summary["compare"] or None, format_meta(summary))`；
   - 异常 → `gr.Error(str(exc))`。
3. `重置`：
   - 从 `_RUNTIMES` 弹出 session；清空计划/状态/画廊/成品/对照/运行信息；
   - 返回 `("", "先上传图片、选风格，然后点「生成计划」", "", [], None, None, "")`。

会话表管理：

- `_RUNTIMES` 上限 50；超过时按插入顺序删最旧（`next(iter(_RUNTIMES))`）；
- 提供 `def runtime_for_session(session_id: str) -> AgentRuntime | None` 供测试/调试；
- 不把 runtime 写进 Gradio State，State 只存字符串 session_id。

返回 dict 的键固定，供 A1-4b 和测试使用：

```python
{
 "input","style","mode","hard","goal","extra","max_images","mock",
 "plan_btn","run_btn","reset_btn","session",
 "plan","status","gallery","final","compare","meta",
}
```

---

## 3. 测试：`tests/test_agent_ui.py`（≥ 12 条）

全部离线；`runs_root`/`outputs_dir` 用临时目录；不启动 Gradio 服务。

1. 表单显式风格：`goal=""`、`style="水彩"`、硬要求 `["不改脸","不加字"]`、`max_images=2` → Brief 的 `scenario=="style"`、`style=="水彩"`、硬要求两项、`max_images==2`。
2. 空 goal 自动补 `"把这张图改成水彩"`。
3. 无输入图 → `AgentUIError`，消息含"上传"。
4. 无风格且无 goal → `AgentUIError`，消息含"选择风格"。
5. 不存在的风格 → `BriefError`，消息含"不存在"。
6. `extra` 非空时写进 `brief.extra["extra_text"]`；为空时回退 goal。
7. `format_plan`：含"计划"、3 个步骤、`¥0.12`、`20–90`。
8. `format_summary` 完成态：含"完成"、"生成"、成品文件名；mock 时含"演练"。
9. `format_summary` 失败态：含"失败"、"评审未通过"、硬失败中文。
10. `gallery_paths`：两条 attempt 只保留真实存在的，缺失的跳过。
11. `format_meta`：含 run_id、图片张数、金额、真实/演练。
12. `build_agent_tab()` 能在 `with gr.Blocks():` 里构建，返回 18 个键，组件类型正确；不 launch。
13. `_RUNTIMES` 上限：插入 51 个 fake runtime 后只剩 50 个（可用 `object()` 占位，测试后清理）。
14. mock 全流程：用 `build_brief_from_form` + `AgentRuntime`（临时目录）跑通，`format_summary` 含"完成"，`gallery_paths` 非空，成品存在。
15. 源码接线检查（为 A1-4b 留钩子）：`agent/ui.py` 里存在 `build_agent_tab`、`HARD_OPTIONS`、`_RUNTIMES`；不要检查 `app.py`（本任务不改）。

---

## 4. 硬约束

- 只新增：`agent/ui.py`、`tests/test_agent_ui.py`。
- **不改**：`app.py`、`demo_app.py`、`modules/`、`agent/` 下任何现有文件。
- 不启动 Gradio 服务；不调用真实 API；测试默认 mock。
- 不新增第三方依赖（gradio 6.32 已有）。
- 不提交 Git。

---

## 5. 验收

1. `py -3.13 -m py_compile agent/ui.py tests/test_agent_ui.py` → exit=0。
2. `py -3.13 -m unittest tests.test_agent_ui -v` → 全过，贴条数。
3. `py -3.13 -m unittest tests.test_runtime tests.test_critic tests.test_brief tests.test_planner` → 全过。
4. 全量 `py -3.13 -m unittest discover -s tests -p "test_*.py"` → `619 + 新增`（预计 634 左右），唯一 error 仍是 `test_style_lab_mock`。
5. 打印 `format_plan` 与 mock `format_summary` 的实际输出（各 10 行以内）。
6. `git status --short` → 只多出 `agent/ui.py`、`tests/test_agent_ui.py`；`app.py` mtime 不变。

---

## 6. 交付格式

`trae_result.md` 覆盖写：

- `status`
- `changed_files`
- `new_api`（build_brief_from_form / build_agent_tab 返回键）
- `run_log`
- `sample_output`（format_plan + format_summary）
- `remaining_issues`

只写文件、数字、命令输出。
