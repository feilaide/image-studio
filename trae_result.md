# 133 号交付：v83 收口 —— 记忆墙还原联动「细节调试」+ 文档同步 + 三视口/全量回归

status: success（132 的手动区简化已交付；本轮把「点创作记忆缩略图 → 左栏细节调试 / `chat_state`」接上，README / `docs/项目总控.md` 按 132 之后的真实形态同步，`agent/kb.py` 无需改。全量 **1203 tests**（唯一已知 error 仍是环境缺 pytest）、`eval --mock` 3/3、`e2e_smoke.py` **67/67 PASS**、三视口（1440×900 / 1024×768 / 606×695）走查全过、0 pageerror）

## 1. 改动文件清单

| 文件 | 改动 |
|---|---|
| `agent/ui.py`（3234 → 3256 行） | ① `_restore_from_record(record)` 末尾追加 2 个返回值：`new_state`（dict：`intent`(= `director.Intent.to_dict()`，含 scenario/style/shots/aspect/concept)、`style`、`hards`、`concept`、`image`(文件存在才填)）与 `render_tune_box(new_state)`，返回 **8 → 10 值**；② `_on_pick_memory(evt, memory)` 越界分支改 `(gr.update(),) * 10`；③ `memory_list.select` 的 `outputs` 末尾补 `chat_state, tune_box`（8 → 10）；④ 注释改成「对话 + 表单 + 左栏细节清单」 |
| `app.py` | 无改动（132 后为 3610 行）；`tune_go_style` / `tune_go_img` 读的就是 `_agent_panel["chat_state"]`，之前还原没写这个 state，所以点 `🎨 风格` / `🖼 原图` 会按旧的（或空的）state 跳 —— 现由 `_restore_from_record` 一并写回，无需改 app.py |
| `tests/test_memory_tune_v84.py` | **新增 8 条**：`_restore_from_record` 返回 10 值 / state 能喂给 `render_tune_box`（含风格名与创意名、不是空态）/ 空 record 不崩（仍有「场景」一行）/ 图片已丢失时 `image` 不写进 state / `None` record 不抛 / `_on_pick_memory` 越界 10 个 `gr.update()` / 合法下标能还原 / `memory_list.select` 的 outputs 含 `chat_state` 与 `tune_box` |
| `tests/test_agent_ui.py` | 三处长度断言 8 → 10；`test_pick_memory_by_index` 补 `chat_state`（`intent.style` / `style` / `image`）与细节清单（含「国风」）断言 |
| `README.md` | ① 功能表：风格渲染改「上传 → 选风格 → 出图 → 保存 / 送回调色 + 折叠的「➕ 新建风格」」；创作工坊改「单页手动合成」并写清左输入 / 右结果 / 生成总提示词 / 保存 / 送回调色；② 左栏说明补「点一格还原当时的对话和表单，**左上「细节调试」同步刷成那条记录的细节**，`🎨 风格` `🖼 原图` 也跟着换」；③ `e2e_smoke.py` 55 项 → **67 项**；④ 测试文件数 64 → **94** |
| `docs/项目总控.md` | ① 第 1 节三大功能：风格渲染 / 创作工坊改成 132 后的口径（原「梗图工坊」并入创作工坊）；② 1.1 新增一条 **v83 收口 / v84（132~133 号）** 记录（风格渲染删反哺与子风格延展、创作工坊 4 步 → 单页、`app.py` 4242 → 3610 行、133 记忆还原联动细节调试）；③ e2e 项数补「v84 / 132 号起 67 项」；④ 测试数 848 → **1203** |
| `agent/kb.py` | **无需改**：全文搜「四步 / ① 准备 / 角色设计 / 子风格 / 反哺 / 我的风格创作 / 进入设计」0 命中；现有一句「点左栏「细节调试」里的 🎨 风格、🖼 原图 跳过去」依旧成立 |

未 commit / 未 push；未真调 API。

## 2. grep 复核（旧写法 0 残留）

```
grep -nE "studio_steps|design_tabs|rd_gen_btn|sd_gen_btn|ed_gen_btn|prepare_indie_btn|char_preview|revise_btn|finalize_btn|reopen_btn|final_image|child_gen_btn|fb_feedback_btn|fb_refine_btn|scene_state" app.py
→ 0 命中

grep -nE "进入设计|设计步骤|成品定稿|子风格|结果反哺" README.md agent/kb.py agent/ui.py
→ 0 命中

grep -nE "…同一批标识…" e2e_smoke.py
→ 1 处：e2e_smoke.py:107 `document.querySelectorAll('#studio_steps, [id^="step_"]')`
   （故意用来断言这些子 Tab 容器都不存在，计数必须为 0 才 PASS）

grep -nE "进入设计|设计步骤|成品定稿|子风格|结果反哺" docs/项目总控.md
→ 仅第 18 行新增的「v83 收口 / v84」历史记录段里出现（描述被删掉的东西），按任务书属允许的历史段落
```

## 3. 全量回归（原文）

```
ERROR: test_style_lab_mock (unittest.loader._FailedTest.test_style_lab_mock)
ModuleNotFoundError: No module named 'pytest'
Ran 1203 tests in 161.450s
FAILED (errors=1)
```

测试数 **1195 → 1203**（新增 `tests/test_memory_tune_v84.py` 8 条；其余是断言长度从 8 改 10）。唯一 error 仍是既有的「环境缺 pytest」。
`eval\agent_eval.py --mock` → **总结果：3/3 通过**（`zhugeqing_meme` / `fanren_bianjie` / `mieba_zhapi`）。
`e2e_smoke.py --url http://127.0.0.1:7876/ --shots %TEMP%\v84_133` → **SMOKE PASS (67/67 passed)**。

## 4. 三视口走查（截图 `%TEMP%\v84_133\`）

实测（`getBoundingClientRect` + `scrollWidth - clientWidth`）：

| 视口 | 页面 | `#agent_side` | 横向溢出 | 悬浮球 |
|---|---|---|---|---|
| 1440×900 | 创作助手首页 | 248×808 可见（x=18,y=70） | 0 | 隐藏 |
| 1440×900 | 创作工坊单页 | 0×0（隐藏，主区铺满） | 0 | 102×40（右下 1316,838） |
| 1440×900 | ← 回到创作助手 | 248×808 回来 | 0 | 隐藏 |
| 1024×768 | 创作助手首页 | 248×676 可见 | 0 | 隐藏 |
| 1024×768 | 创作工坊 / 风格渲染 / 智能调色 | 隐藏（主区铺满） | 0 | 102×40 |
| 606×695 | 智能调色 / 创作工坊 | 0×0（隐藏） | 0 | 85×34 |

- [x] **1440 首屏 = 独立创作助手（无全局侧栏）**：左栏「＋ 新对话 / 细节调试（空态：聊一句、出了方案后…）/ 创作记忆（还没有作品，先做一个。）」；hero「今天想创作点什么？」+ 一行四段能力小字 + 三张建议卡（`01_home_1440.png`）。
- [x] **`🛠 手动调试` → 创作工坊单页**：侧栏回来并高亮「创作工坊」；主区两列，悬浮球在右下；开小窗 / 关小窗正常（`02_studio_1440.png`、`03_float_panel_1440.png`）。
- [x] **风格渲染 / 智能调色**：主链路完整；风格渲染只剩一个折叠「➕ 新建风格（保存到风格库）」；点 `.back-to-agent`「← 回到创作助手」回首页，侧栏与悬浮球一起隐藏（`04_style_1440.png`、`05_color_1440.png`、`06_back_to_agent_1440.png`）。
- [x] **1024×768**：三页手动 Tab 无横向溢出、无整页纵向异常；`#agent_side` 仍在（≥900 显示）；创作工坊里左侧两卡并排、结果列自动落到底部（Gradio Row 换行），需要下滚看结果（`07_home_1024.png`、`08_studio_1024.png`、`09_style_1024.png`、`10_color_1024.png`）。
- [x] **606×695**：无横向溢出；`#agent_side` 隐藏；创作工坊两卡仍并排（各 ≈250 宽）不溢出；悬浮球 / 小窗可用（`11_color_606.png`、`12_studio_606.png`、`13_float_606.png`）。*（606 下全局侧栏是既有的浮层抽屉，点顶部 `‹` 收起后才看到正文）*
- [x] **记忆墙还原 → 细节调试联动**：**用单测覆盖**（任务书允许的两条路之一）——`tests/test_memory_tune_v84.py` 6 条 + `tests/test_agent_ui.py::test_pick_memory_by_index` 断言「返回 10 值 / `chat_state.intent.style`=国风 / `style`=国风 / `image`=那条记录的图 / 细节清单 HTML 含「国风」不是空态」；浏览器端没有真造一条记忆：本机是**真实模式**（顶栏显示 `● 真实模式`），演练模式跑一轮会在 `outputs/_mock/` 落占位图，为守住「不碰 outputs/」这条约束，改为单测 + 空态实拍（`01_home_1440.png` 里 `#agent_tune_box` 为空态、`tune_go_style` / `tune_go_img` 的 state 来源已在源码层确认）。
- [x] **全程无 pageerror、无断图**（`ERRORS []`）。

**`app.py` 行数：4242 → 3610（-632，132 号完成）；`agent/ui.py` 3234 → 3256（+22，133 号）。**

## 5. 132 号（上一轮，已交付，摘要留档）

- **风格渲染瘦身**：删「🔁 结果反哺 & 风格养成」「子风格延展」两块 + 绑定 + `_do_child_style`/`_do_feedback`/`_do_refine`；「🎨 我的风格创作」只留 `new_style_*` 一组，标题改「➕ 新建风格（保存到风格库）」。
- **创作工坊单页**：`studio_steps` 向导壳、② 设计页（30 个 `rd_*`·`sd_*`·`ed_*` 控件 + 三套比例 + 三个生成回调）、④ 成品页（改画面 / 改字幕 / 定稿 / 退回）、① 的 `char_preview` / `prepare_indie_btn` / `_do_prepare_indie` 全删；左列两小卡（A 主角·场景 / B 梗元素·画面风格·补充设定·生成总提示词·高级折叠）+ 右列结果（生成预览 → 预览图 480 → 状态 → 保存 / 送回调色 → 保存结果）。
- `_do_preview(role_name, scene_img, scene_text, elem_names, total_prompt, provider) -> (img, status)`；`_do_total_prompt_gen(role_name, scene_text, elem_names, style, extra, scene_img, style_override)`；`save_meme` / `send_to_color` 输入改 `preview_image`；`manual_btn.click` 与 `elem_browser_apply.click` 的 outputs 去掉 `studio_steps`。
- 单页实测：`🎬 生成预览` y=98、预览图 154→634、`💾 保存图片` bottom=806、`↩️ 送回调色` bottom=862、`✨ 生成总提示词` bottom=855 —— 主链路都在 1440×900 一屏内（整页 `docScrollH≈1072`，只有「高级·查看/编辑提示词」展开后要下滚）。
- 测试 1196 → 1195 → **1203**（新增 `test_manual_slim_v84.py` 11 条 + `test_memory_tune_v84.py` 8 条；删掉 12 条只测已删控件的断言）；e2e 55 → **67 项**。

## 6. 已知遗留

1. **记忆还原的浏览器实测没做**（只做了单测 + 源码层确认）：本机真实模式下跑一轮演练会往 `outputs/_mock/` 落图，与「不碰 outputs/」冲突；要人工验证可在顶栏切 `○ 演练模式` 说一句 → 出图 → 点左栏记忆缩略图看「细节调试」是否跟着换。
2. **1024×768 下创作工坊的结果列会掉到输入区下面**（左右两列 `min_width` 之和 820 > 主区 ≈690，Gradio Row 自动换行）——无横向溢出，但要多滚一屏；1440 正常两列。
3. **606 下全局侧栏是浮层**（v82 既有行为），进手动页后要先点顶部 `‹` 收起才看得到正文。
4. `data/last_refresh.txt`（2026-12-20 → 2027-01-01）与 `data/meme_db.json`（追加热点梗条目 + 重新序列化）被**启动 app 时的「每日一次热点静默抓取」**自动更新——产品固有行为，不是本轮代码改动，未手工编辑、未提交；如要复原可 `git checkout -- data/`。
5. `compose_*` / `final_*` 这批旧 CSS 类仍留在 `CUSTOM_CSS`（无组件引用，无害），留待下次统一清；`_design_ai_prompt` / `_design_revise` / `_design_gen` 保留给 `e2e_v30_real.py` 与单测。
