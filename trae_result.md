# 104 号交付：演练 / 测试产物隔离（outputs/ 不再被占位图和测试图污染）

status: success（mock 成品改落 `outputs/_mock/`；测试脚本改写到系统临时目录；新增 6 条回归测试锁死；全量 **892 tests** 连跑两遍，outputs 顶层 **36 → 36** 不变；`e2e_smoke.py` **20/20**）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/runtime.py` | `_handle_deliver`（646–648 行）：`target_dir = self.outputs_dir / "_mock" if ctx.mock else self.outputs_dir`，`target_dir.mkdir(...)` 后仍拼 `agent_{run_id}_{safe_style}.jpg`；文件名/note/`data["final"]` 口径不变，真实模式零改动；docstring 补「104 号：mock 运行的成品落 outputs/_mock/，不进作品库」 |
| `tests/test_caption_local.py` | 顶部加 `import tempfile` + `OUT_DIR = Path(tempfile.mkdtemp(prefix="is_caption_"))`；三处 `PROJECT_ROOT / "outputs"` 改成 `OUT_DIR`（`_meme_test_2x2/1x4/long.jpg`）。这是「跑一次单测长 3 张图」的源头 |
| `tests/test_outputs_clean.py` | **新增**（6 条 / 98 行）：`TestMockDeliver` 三条（mock → 父目录 `_mock` 且顶层无 `agent_*.jpg`；真实模式父目录仍是 `outputs`；`_mock/agent_x.jpg` + `real.jpg` 混放时 `app._collect_works` 只返回 `real.jpg`、`total==1`）、`TestCaptionScript` 两条（源码含 `mkdtemp`、不含 `PROJECT_ROOT / "outputs"`；outputs 无 `_meme_test_*` 残留）、`TestOutputsDirUntouched` 一条（`tests/test_*.py` 里除手动脚本与自身外无 `PROJECT_ROOT / "outputs"`） |
| `tests/test_agent_auto.py` | 老用例 `test_run_batch_mock_end_to_end`（183 行）断言父目录由 `self.out` 改为 `self.out / "_mock"`（104 的预期变更；其余断言未动） |

未动：`modules/gateway.py::_mock_image`、真实出图链路、`_collect_works`（子目录本来就不在 `iterdir()` 的文件集合里）；未 commit / push。

## 为什么这样就够了

- `app.py::_collect_works`（49–62 行）是 `root.iterdir()` + `p.is_file()` + 排除 `_` 前缀 —— 子目录直接不满足 `is_file()`，`_mock/` 天然扫不到，作品库零改动。
- 下游拿成品路径的地方全都读 `summary["final"]`（对话层预览、运行记录、对照图），改落点不影响调用方。
- 顺带清掉历史遗留的 3 张 20:15 生成的 `_meme_test_*.jpg`（旧脚本产物，非真实作品）；现 outputs 顶层 36 个文件 = 26 jpg（含 8 张真实 `agent_*.jpg`）+ 1 png + 8 json + 1 `.gitkeep`，一个真实文件都没删。

## 验收

1. 新测试单跑：`py -3.13 -m unittest tests.test_outputs_clean` → **Ran 6 tests … OK**。
2. 全量第一遍：`Ran 892 tests in 32.843s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）。
3. 全量第二遍：`Ran 892 tests in 43.766s`，`FAILED (errors=1)`，同一条。
4. outputs 顶层计数：跑前 **36** → 第一遍后 **36** → 第二遍后 **36**；`_meme_test_*` 计数 **0**；顶层 `agent_*` 计数 **8**（均为既有真实成品，前后不变）；仓库内 `outputs/_mock/` **不存在**。
5. `py e2e_smoke.py --url http://127.0.0.1:7865/ --shots %TEMP%\p104_shots` → **SMOKE PASS (20/20 passed)**；跑完 outputs 仍 **36** 个文件、无 `_mock/`（冒烟只点入口不跑完整创作，未触发交付）。
6. 服务已停，7865 仅剩 TimeWait，无 LISTEN。
