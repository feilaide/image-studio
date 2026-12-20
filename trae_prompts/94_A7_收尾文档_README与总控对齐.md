# 94 — A7 收尾文档：README + 项目总控/项目记忆对齐 + 密钥文件防泄漏

> v2 阶段表（A4-1 ~ A6）已全部交付并复核（最新 816 tests）。
> 这一轮**只写文档 + 两行防泄漏配置，不改任何代码/UI/测试逻辑**。

---

## 1. 新建根目录 `README.md`（给 GitHub 公开 / 网申看的门面）

要求：中文、克制、可扫读（标题 + 短段 + 表格/列表），**约 120–180 行**；不写营销腔；事实与代码一致，不夸大（没做的别写）。

必须包含这些小节（顺序可调）：

1. **标题 + 一句话**：`# Image Studio`；本地运行的 AI 图片创作工作台（Python + Gradio 6.32），带一个「全站管家式」创作 Agent。
2. **功能一览**（表格或列表，三块）：
   - 智能调色（本地算法，不出网不花钱）/ 风格渲染（Seedream 4.0 图生图，8 个内置风格，轻量·彻底两档）/ 创作工坊（多元素合成、梗图、热点选题等）；
   - 资产库：风格库（8 个内置风格 + 自定义）、元素角色库、作品库（`outputs/` 扫图）；
   - 创作 Agent（v2）：见下一节。
3. **创作 Agent（本项目的核心差异）**：
   - 形态：底部居中命令条 → 对话层（左「创作记忆」缩略图墙 · 中对话 · 右 ⚙ 参数抽屉）；首次进站自动打开；
   - 能力：说需求 → 出计划卡 → 确认出图 → 成品图直接进对话气泡 →「🎛 去细节区微调」把手动表单填好；连续创作（「再暖一点」「换成赛博朋克」「彻底一点」）；
   - 三条体验脚本（水彩头像 / 梗图 / 电影感）：点一下自动放示例图、出计划、出图并记一条记忆；
   - 13 条功能答疑知识库（`agent/kb.py`）：演练模式本地直答，真实模式作为 system prompt 的事实源；
   - 创作记忆图墙：最多 12 条，存浏览器 `localStorage`，点一格还原当时对话与表单；
   - 后端自动创作 CLI（开发者自用）：`py -m agent.auto --count 3`（默认演练模式，不花钱不出网；`--real` 才真调 Seedream）→ 选题 → 批量出图 → 成品进 `outputs/` 作品库；`--plan-only` 只看选题；manifest 在 `runs/auto/`；
   - 模型：对话/意图解析走 `ARK_EP_CHAT_THINK`（GLM 5.3，方舟接入点；不配则回退 `ARK_EP_VISION`）；生图走 Seedream 4.0（¥0.12/张）；**默认演练模式不出网**。
4. **快速开始**：
   - 环境：Python 3.13、Windows（macOS/Linux 亦可）；
   - `pip install -r requirements.txt`；复制 `.env.example` → `.env` 填 key；
   - 启动：`py app.py`（或双击 `启动程序.bat`）→ 浏览器开 `http://127.0.0.1:7860`；
   - 自动创作：`py -m agent.auto --count 3 [--real] [--plan-only] [--max-cost 1.0] [--topics "A,B"] [--style 古典油画]`（或双击 `自动创作.bat`）。
5. **配置项（`.env` 变量名表，只写变量名与用途，不写任何真实值）**：
   - `ARK_API_KEY` / `ARK_BASE_URL` / `ARK_EP_VISION` / `ARK_EP_SEEDREAM` / `ARK_EP_CHAT_THINK` / `ARK_CHAT_API_KEY`（对话模型 key，可不填，不填则用 `ARK_API_KEY`）/ `DASHSCOPE_API_KEY` / `QWEN_BASE_URL` / `QWEN_IMAGE_MODEL` / `SILICONFLOW_API_KEY` / `ZIMAGE_BASE_URL` / `ZIMAGE_MODEL` / `AGENT_MAX_IMAGES` / `AGENT_MAX_COST_CNY` / `AGENT_MAX_SECONDS` / `IMAGE_STUDIO_MOCK`。
   - 强调：`.env` 已被 `.gitignore` 忽略，**不要提交任何 key**。
6. **项目结构**（精简目录树）：
   ```
   app.py                 # Gradio 入口（约 4300 行）
   agent/                 # 创作 Agent（19 个文件）：director / chat / kb / brief / planner /
                          #   runtime / executor / critic / gateway 封装 / promptsmith / policy /
                          #   hotspot / auto / ui / runs / ...
   modules/               # 业务模块（16 个）：stylize / style_lab / gateway / color_adjust /
                          #   meme / caption / blueprint / trending / ark_chat / ...
   tests/                 # 63 个测试文件（unittest，离线）
   assets/samples/        # 内置示例图（体验脚本 / 载入示例用）
   data/                  # meme_db.json（本地梗库 332 条）+ 敏感词 denylist
   style_library/         # 风格库（_builtin 8 个 + _custom）
   elements/              # 元素角色库
   outputs/               # 成品（作品库扫描目录，已 gitignore）
   runs/                  # 每次运行的 state.json / events.jsonl / 产物（已 gitignore）
   docs/                  # 设计文档（见「文档索引」）
   trae_prompts/          # 开发过程的任务书（按阶段编号）
   ```
7. **架构（一屏看懂）**：一段 ASCII 或列表：
   `对话/表单 → director.parse_intent（LLM JSON + 规则兜底）→ Brief → planner（计划卡）→ AgentRuntime/Executor（步骤状态机，runs/ 落盘可重放）→ modules/gateway（唯一出网点：路由 / 预算 / 记账 / mock）→ critic（评审 + 自动重试）→ deliver（成品落 outputs/ 进作品库）`。
   加一句：`mock=True` 全程不出网（占位图）。
8. **测试**：
   - 命令：`set PYTHONPATH=. && py -m unittest discover -s tests -p "test_*.py"`（PowerShell：`$env:PYTHONPATH="."; py -m unittest discover -s tests -p "test_*.py"`）；
   - 现状：**816 tests**，815 通过 + 1 个既知 error（`test_style_lab_mock` 依赖 `pytest`，未装时跳过即可）；
   - 特点：全部离线、不调真实 API。
9. **已知限制（诚实写）**：
   - Seedream 4.0 的已知弱点：整幅人物「国风工笔」不可靠、海报文字会残留、身份保持一般、「电影感」有波动（`agent/policy.py` 有登记，Agent 会在计划里提示）；
   - 演示/测试默认「演练模式」出占位图；真实出图按张计费（¥0.12/张）；
   - 单机本地工具，无多用户隔离与配额（未做对外部署）。
10. **文档索引**：
    - `docs/创作Agent方向方案_v2.md`（当前形态：全站管家 + 对话式工作台 + 体验脚本 + 答疑知识库 + 后端自动创作）
    - `docs/创作Agent方向方案_v1.md`（早期方向与地基设计）
    - `docs/项目总控.md`（项目总控）
    - `trae_prompts/`（按阶段编号的任务书：90–94 是 Agent v2 最后几轮）

**硬约束**：`README.md` 内**不得**出现任何真实 API key / `ark-` / `ep-` 接入点 ID / 个人路径 `D:\项目\image-studio`（用相对路径与 `py app.py` 这类通用命令）/ 手机号 / 邮箱。

---

## 2. `.gitignore` 两行防泄漏 + `.env.example` 补一行

1. `.gitignore` 末尾追加：
   ```
   .env.bak*
   .env.*
   !.env.example
   ```
   （根目录现在有一个 `.env.bak_20261215` 明文备份，当前规则**没忽略它**，一旦 `git add -A` 会连 key 一起公开。**不要删用户的 `.env.bak_20261215` 文件**，只加忽略规则。完成后用 `git check-ignore -v .env.bak_20261215` 验证被忽略——如果本机有 git；没有 git 就说明「未验证，本机缺 git」。）
2. `.env.example` 在 `ARK_EP_CHAT_THINK=` 附近补一行占位（不要写真实值）：
   ```
   # 可选：对话/规划模型的 API Key（不填则用 ARK_API_KEY）
   ARK_CHAT_API_KEY=
   ```

---

## 3. 对齐两份「活文档」（增量改，不重写全文）

### 3.1 `docs/项目总控.md`
- 顶部 `最后更新：2026-11-15` → `2026-12-20`；
- 在第 1 节「项目定位」下面或文末新增一节 `## 创作 Agent v2（2026-12 已交付）`，内容 8–12 行：
  - 形态（底部命令条 → 对话层 / 左创作记忆墙 / 右参数抽屉）；对话式工作台（计划卡→确认→成品气泡→连续改）；
  - 三条体验脚本（91 号）、13 条答疑知识库（92 号）、后端自动创作 CLI（93 号，`agent/auto.py`）；
  - 模型：对话 `ARK_EP_CHAT_THINK`（GLM 5.3）· 生图 Seedream 4.0；默认演练模式；
  - 测试：816 tests（1 个既知 error 缺 pytest）；详细设计见 `docs/创作Agent方向方案_v2.md`。
- 不改原有已过时的历史章节（除非日期/事实直接冲突）。

### 3.2 `项目记忆/00_当前状态.md`
- 顶部更新时间改为 `2026-12-20`；
- 「当前版本」段改成当前事实：v2 Agent 阶段全部完成（A4-1~A4-3、A5-1、A5-2、A6），最新任务书 93 号；测试 816（1 既知 error）；并保留一句「远端仓库仍停在 v75，后续改动未提交」。

### 3.3 `项目记忆/01_待办与已知问题.md`
- 顶部更新时间改为 `2026-12-20`；
- 原来的 3 条未完成 + 「已知坑」「长期未启动」**原样保留**；
- 在「未完成 / 待确认」尾部追加 4 条（用户未表态，别写成已决）：
  - 真实 API 联调（对话 GLM / 生图 Seedream）——待用户确认后才跑；
  - `style_library/_custom/验收专属自然风` 是否删除；
  - 「创作记忆只记出过图的作品而非完整聊天」未明确表态；
  - `qwen-image` 是否作备用路由未决。

### 3.4 `docs/创作Agent方向方案_v2.md`
- 在 §3 阶段表下方加一行进度注记：`> 进度（2026-12-20）：A4-1~A6 全部交付并复核（任务书 82–93 号，测试 816），A6 = 93 号 CLI。`

---

## 4. 验证与交付（不改代码，所以只需轻量验证）

1. `py -m unittest discover -s tests -p "test_*.py"` 仍 **816 tests / 1 error**（不新增）；
2. `Select-String -Path README.md -Pattern "ark-|sk-|ep-2026|D:\\项目|86132"` → **0 命中**（无 key、无盘符、无个人信息）；
3. `get-content .gitignore` 含 `.env.bak*`；
4. `README.md` 行数 120–180 之间；含「快速开始」「测试」「已知限制」「文档索引」四个标题；
5. 报告 `trae_result.md`：改了哪些文件 + 每个文件行数 + 上面 4 条验证结果。

---

## 5. 不要做的事

- 不改任何 `.py` 文件（`app.py`、`agent/*`、`modules/*`、`tests/*` 全部零改动）；
- 不删 `.env` / `.env.bak_20261215`（只加 ignore 规则）；
- README 不放真实截图文件（仓库里没有当前 UI 的截图，别硬引用旧图）、不写未来计划当已完成事实；
- 不执行 `git add / commit / push`（用户明确说不用 commit）。