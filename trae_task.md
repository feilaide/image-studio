# 当前任务：A7 收尾文档：README + 总控/项目记忆对齐 + 密钥防泄漏（94 号）

完整任务书：`trae_prompts/94_A7_收尾文档_README与总控对齐.md`

## 93 号我已复核通过（816 tests，1 error 仍是老的 test_style_lab_mock）
- 我自己在临时目录跑了 CLI 全套：`--plan-only` 不创建 out/runs 目录（退 0）；`--topics "春樱湖景,赛博雨夜" --style 古典油画 --plan-only` → 2 条自由命题、风格全古典油画；
- `--count 2` 演练批量 → 2 张成品 + manifest；同一 runs 目录再跑 → 自动去重换了下两条选题（used.json 4 个 id）；
- `--count 3 --max-cost 0.15` → 成功 1 · 跳过 2（原因：预算不足），out 目录 1 张；
- `app._collect_works(tmp_out)` 4/4 全扫到；manifest 字段齐全（batch_id/items/totals/used_file…）；`自动创作.bat` 82 字节无 BOM。
- Trae 在真实 outputs 写的 4 张占位图 + 2 个 manifest + used.json 已存在。**v2 阶段表（A4-1~A6）全部完成。**

## 这一轮要做的（只写文档 + 两行防泄漏，不改任何 .py）
1. **新建 `README.md`**（根目录，120–180 行，中文、可扫读）：标题一句话 / 功能一览（三模块 + 三资产库 + Agent）/ 创作 Agent 能力（对话层、3 体验脚本、13 条答疑 KB、创作记忆、连续改、`agent.auto` CLI）/ 快速开始（pip install -r requirements.txt、.env、`py app.py`、`py -m agent.auto`）/ .env 变量名表（只列名字）/ 精简目录树 / 架构一屏 / 测试（816 tests，1 既知 error）/ 已知限制 / 文档索引。
   **硬禁止**：README 里不得出现 `ark-` / `sk-` / 接入点 ID / `D:\项目` 盘符 / 任何个人信息。
2. **防泄漏**：`.gitignore` 追加 `.env.bak*`、`.env.*`、`!.env.example`（根目录有个明文 `.env.bak_20261215` 现在没被忽略！**不要删它**）；`.env.example` 补一行 `ARK_CHAT_API_KEY=`（占位）。
3. **对齐活文档（增量改）**：
   - `docs/项目总控.md`：日期→2026-12-20，新增「创作 Agent v2（2026-12 已交付）」一节（形态/三脚本/13 条 KB/auto CLI/模型/816 tests）；
   - `项目记忆/00_当前状态.md`：日期→2026-12-20，版本段改「v2 Agent 阶段全部完成，最新任务书 93 号，816 tests / 1 既知 error；远端仓库仍停在 v75 未提交」；
   - `项目记忆/01_待办与已知问题.md`：日期→2026-12-20；原内容原样保留；尾部追加 4 条待确认（真实 API 联调待确认 / `验收专属自然风` 是否删 / 创作记忆范围 / qwen-image 备用路由）；
   - `docs/创作Agent方向方案_v2.md`：阶段表下加一行进度注记（2026-12-20：A4-1~A6 全部交付并复核，任务书 82–93，816 tests）。

## 硬约束
不改任何 `.py`；不删 `.env` / `.env.bak_20261215`；README 不放旧截图；不执行 git add/commit/push。

## 验证
全量测试仍 816 / 1 error；`Select-String README.md -Pattern "ark-|sk-|ep-2026|D:\\项目|86132"` 0 命中；`.gitignore` 含 `.env.bak*`；README 120–180 行且含「快速开始/测试/已知限制/文档索引」标题。

## 交付
`trae_result.md`：改动文件 + 行数 + 4 条验证结果。