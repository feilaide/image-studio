# A3-5 Prompt 编译器：把一句话拆成五段，按模型缺陷加禁令

> 项目：Image Studio ｜ `D:\项目\image-studio`
> 背景（用户明确方向）：不靠“出多张挑一张”，靠 Agent 的规划与提示词能力提升单张质量、避开模型已知缺陷。
> 现状事实：`planner.plan()` 从未调用 LLM，`TASK_ROUTES["plan.text"]` 定义了但没人用；
> 四个 handler 的 prompt 都是字符串拼接。本轮把“写 prompt”这件事独立出来，先结构化，再交给模型。

## 0. 边界

改：新建 `agent/promptsmith.py`、`agent/runtime.py`（四个 handler 的 prompt 拼装）、`tests/test_runtime.py`、新建 `tests/test_promptsmith.py`。
不改：`agent/policy.py`、`agent/planner.py`、`agent/brief.py`、`agent/critic.py`、`agent/ui.py`、`app.py`、`modules/`。
真实 LLM 调用只在非 mock 下发生；mock 下走规则编译。

---

## 1. `agent/promptsmith.py`

```python
@dataclass(frozen=True)
class CompiledPrompt:
    subject: str
    style_detail: str
    composition: str
    lighting: str
    negative: str
    source: str          # "llm" | "rule"
    notes: str = ""

    def to_prompt(self) -> str:
        """五段拼成一段中文 prompt，段间用换行。"""
```

```python
def rule_compile(brief, *, extra="", style_prompt="") -> CompiledPrompt
def compile_prompt(run, brief, *, extra="", style_prompt="", chat_fn=None) -> CompiledPrompt
```

规则：

1. `rule_compile` 纯函数、不联网，按 brief 字段拆五段（模板见 §2）；
2. `compile_prompt` 先试 LLM：
   - `run.mock` 为真 → 直接 `rule_compile`；
   - 否则调 `gateway.chat(run, SYSTEM, user, task="plan.text")`（或注入的 `chat_fn`）；
   - 返回 `None` / 以 `【MOCK】` 开头 / JSON 解析失败 / 缺字段 → **静默回退** `rule_compile`；
   - 成功后把五段装进 `CompiledPrompt(source="llm")`；
3. LLM 的 system prompt 固定要求“只输出 JSON，不要解释”，user prompt 里带上：场景、用户描述、风格名与风格提示词、参考图张数、硬要求、热点事件（若有）；
4. **任何异常都不许冒泡**：编译失败必须让流程继续（这是本任务的硬约束，不能让 prompt 优化把出图搞挂）。

## 2. 五段模板（规则编译，也是 LLM 结果的兜底结构）

```text
【主体】{subject}
【画风】{style_detail}
【构图】{composition}
【光线】{lighting}
【禁止】{negative}
```

各场景取值：

| 场景 | 主体 | 画风 | 构图 | 光线 | 禁止 |
|---|---|---|---|---|---|
| style | 保留原图人物/主体的五官、发型与姿态，只改画风 | `{风格名}` + 风格提示词前 200 字 | 保持原图构图 | 与原图一致 | 不要任何文字、水印、字幕、logo；不要多余人物；不要变形的手脚 |
| element | 保留原有造型、配色和辨识特征，只画一个主体 | 同上 | 单个主体居中，干净浅色背景 | 柔和均匀 | 同上 + 不要背景残留 |
| meme | `{主角}`（已清洗的短语） | `{风格或写实动漫风}` | 主体突出，允许夸张表情与动作 | 明亮 | 同上 + 不要真实品牌 logo |
| compose | 第 1 张为主角，其余为场景/元素 | `{风格或按描述}` | 多元素自然融合，不堆砌 | 与场景一致 | 同上 |

补充规则：

- `brief.hard_requirements` 有 `no_face_change` → 【禁止】追加“不要改变五官”；
- 有 `no_text` → 【禁止】追加“不要出现文字”；
- 有 `keep_composition` → 【构图】追加“保持原构图”；
- 有 `no_extra_limbs` → 【禁止】追加“不要多手多脚”；
- 风格为 `国风工笔` 且 `brief.inputs` 非空 → 【画风】追加“工笔只用于背景与装饰，人脸保持写实”（policy 里该风格对人像 `unreliable`，这是已知缺陷的规避）；
- 有 hotspot → 【构图】追加一句“热点背景：{event 前 30 字}”。

## 3. `agent/runtime.py` 接入

四个 handler 的 prompt 改为：

```python
compiled = promptsmith.compile_prompt(ctx, brief, extra=extra_text, style_prompt=style_prompt)
prompt = compiled.to_prompt()
```

- `_handle_style` / `_handle_element` / `_handle_meme` 都要换；`_handle_compose` 若在本文件内，一并换；
- 原来的热点块、硬要求、补充文本**不再各自拼接**，全部由五段承载（避免重复）；
- 保留 `gateway.generate(..., task=...)` 的调用方式不变；
- 若 `compiled.to_prompt()` 为空或异常 → 用原字符串模板兜底（保留旧代码路径，注释说明）。

## 4. 测试

### 4.1 `tests/test_promptsmith.py`（新建，+6）

1. `test_rule_compile_has_five_sections`：style brief → prompt 含【主体】【画风】【构图】【光线】【禁止】五个标记；
2. `test_rule_compile_hard_requirements`：勾“不改脸”“不加字” → 【禁止】含“不要改变五官”“不要出现文字”；
3. `test_rule_compile_gongbi_guard`：风格“国风工笔” + 有输入图 → 【画风】含“人脸保持写实”；
4. `test_compile_falls_back_on_mock`：`run.mock=True` → `source == "rule"`；
5. `test_compile_uses_llm_json`：注入 `chat_fn` 返回合法 JSON → `source == "llm"`，五段取自 JSON；
6. `test_compile_falls_back_on_bad_json`：`chat_fn` 返回“随便一段话” → `source == "rule"`，不抛异常。

### 4.2 `tests/test_runtime.py` 调整

现有断言（如 `"保留原有造型" in prompt`、`"热点背景" in prompt`、`task == "style.element"`）**必须继续通过**。
新模板要包含这些词，不许改测试来凑绿；若某条断言确实与“五段结构”冲突，只允许改该条并在 run_log 说明原因。

## 5. 验收

```powershell
py -3.13 -m py_compile agent/promptsmith.py agent/runtime.py
py -3.13 -m unittest tests.test_promptsmith tests.test_runtime
py -3.13 -m unittest discover -s tests -p "test_*.py"
```

全量从 731 起只增不减（预期 +6 = 737）；唯一 error 仍是 `test_style_lab_mock`。

run_log 附一条 mock 下的真实输出：

```text
场景 style → prompt 前 200 字（应能看到五个【】段）
场景 element → 含"保留原有造型"
场景 meme → 含"热点背景"且"主角是"只出现 1 次
```

## 6. 不要做的事

- 不在 mock 下调用真实 API；
- 不让编译失败中断出图；
- 不加“出多张”逻辑（用户已否决）；
- 不改 planner 的步骤结构、不改 policy 的模型路由。

## 7. 交付

`trae_result.md`：`CompiledPrompt` 结构、`rule_compile` 的六条补充规则、四个 handler 的改动点、6 条新用例、
原有断言是否被改（改了哪条、为什么）、全量与三段 prompt 样例。