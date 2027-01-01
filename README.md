# Image Studio

本地运行的 AI 图片创作工作台（Python + Gradio 6.32），在三个基础模块之上带一个「全站管家式」的创作 Agent：
说一句想做什么，它负责查热点、挑风格、排计划、出图，并把成品留在作品库里。

## 功能一览

| 模块 | 能力 |
|---|---|
| 智能调色 | 本地算法（亮度/对比度/饱和度/色温/高光/阴影）+ 滤镜预设 + AI 一键调色；不出网、不花钱 |
| 风格渲染 | Seedream 4.0 图生图，8 个内置风格，一套调好的「标准渲染」口径（主体身份/姿态保住，画风完整重译，背景氛围按画风重新经营）；一条主链路：上传 → 选风格 → 出图 → 保存 / 送回调色，底部一个折叠的「➕ 新建风格（保存到风格库）」 |
| 创作工坊 | **单页「手动合成」**：左列给输入（主角 / 场景图与描述 / 梗元素 / 画面风格 / 出图模型 / 补充设定）→「✨ 生成总提示词」→ 右列「🎬 生成预览」→ 💾 保存图片 / ↩️ 送回调色；多元素合成（1–3 张参考图）、梗图（参考图 + 可选热点背景），热点选题清单照旧 |

资产库三块：

- 风格库：8 个内置风格 + 自定义风格；
- 元素角色库：可复用的角色 / 元素参考图；
- 作品库：直接扫描 `outputs/`，任何落盘的成品都会出现在这里。

## 创作 Agent（本项目的核心差异）

**形态**：打开产品就是「创作助手」独立页（**没有全局侧栏**，助手占满整页）—— 左侧「细节调试」+「创作记忆」/ 中间对话流 / 右侧 ⚙「手动微调」抽屉；手动三模块（智能调色 / 风格渲染 / 创作工坊）与资产库降级为二级页，从顶栏「🛠 手动调试」进。

- 左：上半是「细节调试」（本次创作的场景 / 风格 / 张数·画幅 / 硬要求 / 字幕 / 创意，点 `🎨 风格` `🖼 原图` `🎛 更多微调` 直接跳过去改），下半是「创作记忆」88×88 双列缩略图墙（最多 12 条，存浏览器 `localStorage`，点一格还原当时的对话和表单，**左上「细节调试」同步刷成那条记录的细节**，`🎨 风格` `🖼 原图` 也跟着换）；
- 中：对话流，说需求先出**方案卡**（白底卡片：徽标 / 我理解的梗 / 创意 / 分镜 / 四步 / 预算页脚），确认后成品图直接进对话气泡；空态 hero 下面一行四段能力小字就是新手引导（说需求直接出图 / 组图·字幕 / 联网找梗 / 不满意点着改）；
- 右：⚙「手动微调」抽屉，所有表单参数可手改；
- 手动页与三个资产库右下角常驻 `✦ 创作助手` 悬浮球：点开小窗可以问一句（发过去 = 回助手并当作一次用户消息送出），也可以直接「回到创作助手」；
- 首页默认就是创作助手，不需要点任何入口；顶栏右侧 `● 真实模式 / ○ 演练模式` 点一下切换（配了模型 key 默认真实）。

**能做什么**

- 说需求 → **创意策划**（先给一个好点子：作品名 + 一句话梗 + 画面要点）+ 计划卡（场景 / 风格 / 参考图 / 预估张数与金额）→ 确认出图 → 成品进气泡；比如「给这只柯基做一张赛博朋克风格的海报，要有梗一点，像打工人加班的日常」→《霓虹加班狗：本柯基永不休眠》；
- 「🎛 去手动微调」跳到对应手动 Tab（参数已回填）；手动三页顶部还有「← 回到创作助手」；手动页右下角 `✦ 创作助手` 小窗可随时问一句或回助手；
- 连续创作：出图后直接说「再暖一点」（调色叠在上一张成品上）、「换成赛博朋克」（用原图重渲）、「换个创意」（风格不变，重想一个概念并给出《旧》→《新》对照）；接话改默认继承上一轮的硬要求，明确说「可以加字了 / 可以改构图」才松绑；
- 不再分「轻量 / 彻底」档位：只有一套调好的标准渲染口径，问起会解释清楚；
- 对话细节（98 号真机真实对话验收后补齐）：不想点按钮就直接打字「就按这个做 / 开始吧 / 确认」也会开跑；计划挂着时插问一句功能不会把计划弄丢；中途改主意（「算了，改成水彩吧」）直接在原图上重排；敏感描述单独拒绝、不引导绕过；没过评审只贴「尝试图」，不夸成品、不写进创作记忆；
- 三张建议卡（风格头像 / 梗图 / 调色换画风）：点一下把需求填进输入框，再按 Enter 发给助手；
- 14 条功能答疑知识库（`agent/kb.py`，99 号加了「创意概念是什么」）：演练模式本地直答；真实模式作为 system prompt 的事实源，答不上就直说；
- 后端自动创作 CLI（开发者自用）：`py -m agent.auto --count 3` 选题 → 批量出图 → 成品进 `outputs/`；默认演练模式不花钱不出网，`--real` 才真调 Seedream；`--plan-only` 只看选题不落盘；manifest 在 `runs/auto/`。

**模型**

- 对话 / 意图解析：方舟 GLM 5.3（`ARK_EP_CHAT_THINK`，不配则回退 `ARK_EP_VISION`）；
- 生图：Seedream 4.0，¥0.12/张；
- 默认演练模式：全程不出网，出占位图。

## 快速开始

环境：Python 3.13（Windows 优先，macOS / Linux 亦可）。

```bash
# 1. 依赖
pip install -r requirements.txt

# 2. 配置（复制后填入自己的 key，不要提交 .env）
copy .env.example .env

# 3. 启动工作台
py app.py
# 或双击 启动程序.bat；浏览器打开 http://127.0.0.1:7860

# 4. 后端自动创作（默认演练模式）
py -m agent.auto --count 3
py -m agent.auto --count 3 --real --max-cost 1.0
py -m agent.auto --topics "春樱湖景,赛博雨夜" --style 古典油画 --plan-only
py -m agent.auto --topic "整句创作需求（不按逗号拆句，用 --topic；多条列表才用 --topics）" --style 水彩 --real
# 或双击 自动创作.bat
```

## 配置项（`.env`，只列变量名）

| 变量 | 用途 |
|---|---|
| `ARK_API_KEY` | 方舟 API Key（生图 / 视觉） |
| `ARK_BASE_URL` | 方舟接口地址 |
| `ARK_EP_VISION` | 视觉理解接入点 |
| `ARK_EP_SEEDREAM` | Seedream 图生图接入点 |
| `ARK_EP_CHAT_THINK` | 对话 / 规划接入点（可选） |
| `ARK_CHAT_API_KEY` | 对话模型 Key（不填则用 `ARK_API_KEY`） |
| `DASHSCOPE_API_KEY` | 通义千问 Key（备用） |
| `QWEN_BASE_URL` | 通义接口地址 |
| `QWEN_IMAGE_MODEL` | 通义生图模型名 |
| `SILICONFLOW_API_KEY` | 硅基流动 Key（备用） |
| `ZIMAGE_BASE_URL` | 硅基流动接口地址 |
| `ZIMAGE_MODEL` | 硅基流动生图模型名 |
| `AGENT_MAX_IMAGES` | 单次任务最多出图张数 |
| `AGENT_MAX_COST_CNY` | 单次任务金额上限 |
| `AGENT_MAX_SECONDS` | 单次任务时长上限 |
| `IMAGE_STUDIO_MOCK` | 1 = 强制演练模式 |

`.env` 已被 `.gitignore` 忽略，**不要把任何 key 提交到仓库**。

## 项目结构

```
app.py                 # Gradio 入口（约 4300 行）
agent/                 # 创作 Agent（19 个文件）：director / chat / kb / brief / planner /
                       #   runtime / executor / critic / gateway 封装 / promptsmith / policy /
                       #   hotspot / auto / ui / runs ...
modules/               # 业务模块（16 个）：stylize / style_lab / gateway / color_adjust /
                       #   meme / caption / blueprint / trending / ark_chat ...
tests/                 # 94 个测试文件（unittest，全部离线）
assets/samples/        # 内置示例图（体验脚本 / 载入示例）
data/                  # meme_db.json（本地梗库 332 条）+ 敏感词 denylist
style_library/         # 风格库（_builtin 8 个 + _custom）
elements/              # 元素角色库
outputs/               # 成品（作品库扫描目录，已 gitignore）
runs/                  # 每次运行的状态 / 事件 / 产物（已 gitignore）
docs/                  # 设计文档
trae_prompts/          # 开发过程的任务书（按阶段编号）
```

## 架构一屏

```
对话 / 表单
  → director.parse_intent（LLM JSON + 规则兜底）
  → Brief
  → planner（计划卡）
  → AgentRuntime / Executor（步骤状态机，runs/ 落盘可重放）
  → modules/gateway（唯一出网点：路由 / 预算 / 记账 / mock）
  → critic（按硬要求评审 + 自动重试）
  → deliver（成品落 outputs/，自动进作品库）
```

`mock=True` 时整条链路不出网，出占位图，用于演示与测试。

## 测试

```bash
# Windows PowerShell
$env:PYTHONPATH="."; py -m unittest discover -s tests -t tests

# cmd / bash
set PYTHONPATH=. && py -m unittest discover -s tests -p "test_*.py"
```

现状：**848 tests**，847 通过 + 1 个既知 error（`test_style_lab_mock` 依赖 `pytest`，本机未装时跳过即可）。
全部单元测试离线运行，不调真实 API。

整站冒烟（可选，需要本机装了 Playwright + Edge）：

```bash
py app.py                     # 另一个窗口先把工作台跑起来（默认 7860）
py e2e_smoke.py               # 走助手独立页 / 左栏细节调试 / 悬浮小窗 / 创作工坊单页 / 风格渲染主链路 / 溢出与断图，共 67 项
```

## 已知限制

- Seedream 4.0 的已知弱点：整幅人物「国风工笔」不可靠、海报文字会残留、身份保持一般、「电影感」有波动；
  Agent 在计划里会提示，评审不合格会在预算内自动重试；
- 演示 / 测试默认演练模式出占位图；真实出图按张计费（¥0.12/张）；
- 单机本地工具，无多用户隔离与配额，未做对外部署。

## 文档索引

- `docs/创作Agent方向方案_v2.md`：当前形态（全站管家 + 对话式工作台 + 体验脚本 + 答疑知识库 + 后端自动创作）
- `docs/创作Agent方向方案_v1.md`：早期方向与地基设计
- `docs/项目总控.md`：项目总控（架构、阶段、边界）
- `trae_prompts/`：按阶段编号的任务书（90–94 为 Agent v2 最后几轮）
