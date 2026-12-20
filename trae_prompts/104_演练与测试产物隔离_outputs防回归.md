# 104 — 演练 / 测试产物隔离：outputs/ 不再被占位图和测试图污染（防回归）

> 用户原话：「我观察到 outputs 里面有很多空的纯色图，可能是测试遗留，需要删掉哦。」
> 这批 143 个文件已经由我手动删干净（140 张 `agent_*.jpg` 768×768 的 MOCK 渐变占位 + 3 张 `_meme_test_*.jpg`，释放 6.54MB；
> 现在 outputs 里是 26 张真实 jpg + 8 个 `_test_report_*.json` + `v30_real_104424.png` 等旧文件，**这些都不要动**）。
> 但如果不清源头，**每跑一次单测就会再冒出 3 张 `_meme_test_*.jpg`**，**每次演练模式（mock）交付都会再落一张 768×768 占位图到 outputs 顶层并被作品库扫到**。
> 这个任务只干两件事：① mock / 演练成品改落 `outputs/_mock/`（作品库天然看不见）；② 把测试里写 outputs 的那处改到临时目录；再加回归测试锁死。

---

## 0. 事实锚点

- `agent/runtime.py::_handle_deliver`（627–673 行）：
  ```python
  self.outputs_dir.mkdir(parents=True, exist_ok=True)
  final = self.outputs_dir / f"agent_{ctx.run_id}_{safe_style}.jpg"
  ```
  `ctx` 是 `modules.gateway.RunContext`，**有 `ctx.mock: bool`**（`gateway.create_run` 里 `use_mock = _env_flag("IMAGE_STUDIO_MOCK", False) if mock is None else bool(mock)` 并放进 RunContext）。
  占位图来自 `modules/gateway.py::_mock_image(prompt, task)`（768×768 渐变，「MOCK + task + id」字样）。
- `app.py` 47–60 行 `_collect_works(root, limit)`：`for p in root.iterdir()` → `if not p.is_file() or p.name.startswith("_") ...: continue`——子目录本来就不是 `is_file()`，所以 `outputs/_mock/` 里的东西**不会被作品库扫到**。
- `tests/test_caption_local.py`（**模块级脚本**，被 `unittest discover` import 时就会执行！）：42、52、61 行分别把 `_meme_test_2x2.jpg` / `_meme_test_1x4.jpg` / `_meme_test_long.jpg` 写到 `PROJECT_ROOT / "outputs"`。这就是「跑一次测试就长 3 张图」的源头。
- `tests/test_real_samples.py` 里的 `OUTPUTS_DIR` 只在 `if __name__ == "__main__"` 的手动脚本里用（需要真实 API），**不在 discover 执行路径**，不用改。
- 单测里的 `AgentRuntime(..., outputs_dir=tmp/"outputs", mock=True)` 全是临时目录（`test_agent_ui.py` 1022/1048/1099/1250/1362/1505、`test_runtime.py` 51 等），改 `_handle_deliver` 后这些测试的结果路径会变成 `tmp/outputs/_mock/…`，如断言了父目录需要跟着改。
- outputs 里的 `_test_report_*.json` 是 `test_real_samples.py` 手动跑出来的历史报告，**不要删**。
- 基线测试：以 100–103 号跑完后的数字为准（原始 848）。

---

## 1. `agent/runtime.py::_handle_deliver`：mock 成品落到 `outputs/_mock/`

```python
target_dir = self.outputs_dir / "_mock" if ctx.mock else self.outputs_dir
target_dir.mkdir(parents=True, exist_ok=True)
final = target_dir / f"agent_{ctx.run_id}_{safe_style}.jpg"
```

- 文件名规则不变（`agent_{run_id}_{safe_style}.jpg`）；`note = f"已保存：{final.name}"` 不变；返回 `data["final"]` 就是新路径（对话层预览、运行记录、对照图都跟着这个路径走，无需别的改动）。
- 真实模式（`ctx.mock == False`）**完全不变**。
- 在 docstring 补一句：`mock 运行的成品落 outputs/_mock/，不进作品库。`
- 若发现下游有地方「按文件名前缀/位置」找成品（grep `outputs_dir` / `"outputs"` 在 `agent/`、`app.py` 下的其它引用），确认它们都用 `summary["final"]` 而不是自己拼 `outputs / agent_*.jpg`——有自己拼的就改成用 `final`。

---

## 2. `tests/test_caption_local.py`：写到临时目录

- 顶部加 `import tempfile`，`OUT_DIR = Path(tempfile.mkdtemp(prefix="is_caption_"))`；
- 42/52/61 行改为 `OUT_DIR / "_meme_test_2x2.jpg"` 等（去掉 `PROJECT_ROOT / "outputs"`，去掉 `parent.mkdir` 或留着无害）；打印文案不变；
- 这样 `unittest discover` 再 import 它，也只在系统临时目录写 3 张图，不碰仓库。

---

## 3. 新增回归测试 `tests/test_outputs_clean.py`

1. `TestMockDeliver`：
   - 用 `tempfile.TemporaryDirectory()` 建 `tmp`，造一张 64×64 红色 jpg 作为 `artifacts["image"]`，构造一个最小的 `RunContext`（照 `tests/test_runtime.py` 里现成的造法/或 `SimpleNamespace(run_id="r1", mock=True)`，看 `_handle_deliver` 实际用了 `ctx` 的哪些字段：`run_id`、`mock` 以及 `self.store.artifact_path` 需要 store）——最省事是直接复用 `test_runtime.py` 已有的 runtime 夹具；
   - `mock=True` 跑 `_handle_deliver` → 返回 `data["final"]` 的父目录名是 `_mock`，文件存在，`outputs` 顶层**没有** `agent_*.jpg`；
   - `mock=False` 同法 → 父目录就是 `outputs` 本身（旧行为不变）；
   - 再断言 `app._collect_works(tmp_out)`（把 `tmp_out` 当 root：顶层放 1 张 `_mock/agent_x.jpg` + 1 张真图 `real.jpg`）→ 返回只有 `real.jpg`，`total == 1`。
2. `TestCaptionScript`：
   - 读 `tests/test_caption_local.py` 源码文本：断言 `PROJECT_ROOT / "outputs"` 不出现、含 `mkdtemp`；
   - 或更实在：`importlib` 执行它前后 `list((PROJECT_ROOT/"outputs").glob("_meme_test_*"))` 均为空（`import` 后仍为空）。
3. `TestOutputsDirUntouched`（可省，别做太死）：只断言 `tests/` 下除 `test_real_samples.py`（手动脚本）外没有把文件写到 `PROJECT_ROOT / "outputs"` 的字符串——用 `Grep` 口径的源码扫描：遍历 `tests/test_*.py`，跳过 `test_real_samples.py`，断言 `'"outputs"'` 不出现在写文件语境（简单点：断言 `PROJECT_ROOT / "outputs"` 这种拼接最多 0 处）。

---

## 4. 验收

1. 全量单测跑**两遍**：`$env:PYTHONPATH="."; py -m unittest discover -s tests -p "test_*.py"` → 除 `test_style_lab_mock` 外全绿；报告总数；
2. 记录 outputs 顶层文件数：跑前 `(Get-ChildItem outputs -File).Count` 与跑后一致（2026-12-20 实测 36 个：26 jpg + 8 json + 1 png + 1 `.gitkeep`；若数量不同以你实测为准——关键是**前后一致**）；`outputs/` 下**没有**新出现的 `_meme_test_*.jpg`、新建的 `agent_*.jpg`；
3. `py e2e_smoke.py --url http://127.0.0.1:7865/ --shots <dir>` → **20/20**（演练模式走 Gradio 起服务时是 mock；跑完确认作品库不出现新占位图——顶多 `outputs/_mock/` 里多文件，可以接受，**也可以顺手清理你自己演练产生的 `outputs/_mock/`**）；
4. `trae_result.md`：改动文件/行号、新增测试数、全量数字、outputs 跑前跑后计数。

---

## 5. 不要做的事

- 不删 `outputs/` 里现有的 26 张真实 jpg、`_test_report_*.json`、`v30_real_104424.png`、`_复核加字_*` 等任何现有文件；
- 不改 `modules/gateway.py::_mock_image`、不改真实出图链路；
- 不 commit / 不 push。