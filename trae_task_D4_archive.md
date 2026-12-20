# Trae 任务单 D0：公开试用 Demo（最短路径 + 额度 + 反馈）

## 本轮目标

在不改 `app.py`、不影响现有本地完整版的前提下，新增一个**独立、可公网试用的最小 Demo**，用来先给他人体验并收集反馈。

Demo 只开放「风格渲染」最短路径：选图 → 选风格 → 选重绘档位 → 生成 → 原图/成品对照。不开放智能调色、创作工坊、风格库管理、元素库、作品库。

**验收阶段不要真实调用 API。** 用 monkeypatch 替身证明通路、额度、错误态；真实调用由豆包在验收后做一次。

执行时按 4 个小步推进，不要一口气铺完：D0.1 先落页面骨架与样式 → D0.2 再接额度/生成/反馈后端 → D0.3 补测试 → D0.4 自检并写结果。

---

## 一、新增文件（只允许新增/修改这些）

1. `demo_app.py`（项目根目录，独立入口）
2. `tests/test_demo_app.py`
3. `docs/demo_app_说明.md`（简短运行说明，可选）

**禁止修改 `app.py` 及 `modules/` 下任何现有文件。** 不改 `elements/`、不改 `data/` 里已有运行态文件。

---

## 二、Demo 的边界（先定死）

- 服务端 key：复用 `.env`，由 `modules.stylize` 读取；前端、日志、页面都不得出现 key。
- 只允许 5 个非品牌风格：`古典油画`、`国风工笔`、`水彩`、`电影感`、`赛博朋克`。
  - 不出现吉卜力、皮克斯、迪士尼、新海诚等品牌/作者名。
- 只允许 `轻量` / `彻底` 两档。
- 不保存用户原图到项目目录；生成结果只作为当前页面返回值。
- 每个浏览器 session 最多 2 次；全局每天最多 40 次。额度计数写入 `data/demo_usage.json`（运行态，不入库）。
- 试用事件写入 `data/demo_events.jsonl`（只记风格/档位/成功失败/耗时，不记图片、不记 key）。
- 反馈写入 `data/demo_feedback.jsonl`（只记选项和文本；文本上限 500 字；不记 IP）。
- 不弹窗、不锁 Tab、不做向导；示例图点选只填上传框，不自动生成。

---

## 三、页面结构（从上到下）

### 1. 顶部 Masthead

左侧小字：`IMAGE STUDIO / LIVE`

主标题：`把一张图，变成另一种画法`

副标题：`一个本地 AI 图片工作台的最短路径。选一张图，选一个风格，生成一次。`

右侧小徽标：`PERSONAL PROJECT · 非商业试用`

下面一行轻提示：`这是作品集试用版，只开放风格渲染。完整版本在本地运行。`

### 2. 主区两栏

左栏（操作区，约 5/12）：

- `01 选一张图`
  - 上传框：`gr.Image(type="pil", label="上传图片", sources=["upload", "clipboard"], buttons=[])`
  - 下方三张示例图：人像 / 柯基 / 湖景，来自 `assets/samples/`
  - 示例点选后只填上传框，并显示：`已选示例：人像（AI 生成素材，可直接生成）`
  - 再次上传或换示例时，清空旧结果和旧对照
- `02 选一个风格`
  - `gr.Dropdown`，5 个选项，默认 `水彩`
- `03 重绘强度`
  - `gr.Radio(["轻量", "彻底"])`，默认 `轻量`
- 一行轻提示：`请只上传本人或已获授权的图片；试用版不长期保存原图。`
- 主按钮：`生成成品`
- 状态行：初始 `等待开始`；生成中 `正在生成，通常需要 20–60 秒…`；成功 `完成 · 用时 xx 秒`；失败显示中文错误。
- 额度行：`今日还剩 X / 40 次 · 本次会话还剩 Y / 2 次`

右栏（结果区，约 6/12）：

- 空态：一张安静的占位卡，文字 `成品会出现在这里`，下方小字 `先生成一次，再判断它值不值得继续。`
- 结果图：`gr.Image(label="成品", interactive=False, buttons=["download"])`
- 成功后才显示 `原图 / 成品` 对照行：两张图并排，各限宽 240px；失败/换图/换示例时立即隐藏。
- 结果下方一行：`不满意可以换风格再试；本次会话还有 Y 次。`

### 3. 反馈区（结果区下方，整宽）

标题：`用完后，告诉我哪里最卡`

说明：`不需要客套，选一个最真实的感受。`

- `gr.Radio`：`选图/选风格`、`生成速度`、`结果质量`、`不知道下一步`、`都还好`
- `gr.Textbox`：`想保留什么，或最想改什么？`（可选，最多 500 字）
- 按钮：`提交反馈`
- 提交后显示：`收到，谢谢。你的反馈会进入下一轮修改。`

### 4. 页脚

`Image Studio · 本地优先的 AI 图片工作流 · 2026`

`Demo 仅用于作品集反馈，不承诺商用 SLA。`

---

## 四、后端实现要求

### 4.1 可测试的纯函数

把额度、反馈、参数校验拆成可直接单测的函数，不要全部塞进 Gradio 回调：

- `_today() -> str`
- `_load_usage(path: Path) -> dict`
- `_save_usage(path: Path, data: dict) -> None`
- `_quota_snapshot(path: Path, session_count: int) -> tuple[int, int]`（今日已用、今日剩余）
- `_consume_quota(path: Path) -> tuple[bool, str]`（原子/加锁；日期变了自动重置）
- `_validate_inputs(image, style_name, session_count) -> str | None`
- `_append_jsonl(path: Path, payload: dict) -> None`
- `_feedback_payload(choice: str, text: str) -> dict`

常量：

```python
DAILY_LIMIT = 40
SESSION_LIMIT = 2
DEMO_USAGE_PATH = Path("data/demo_usage.json")
DEMO_EVENTS_PATH = Path("data/demo_events.jsonl")
DEMO_FEEDBACK_PATH = Path("data/demo_feedback.jsonl")
```

`_consume_quota` 用 `threading.Lock`；写入用临时文件 + `replace`，避免并发写坏 JSON。

### 4.2 生成回调

签名建议：

```python
def generate(image, style_name, mode, session_count, request: gr.Request):
    ...
```

返回 7 个值：

1. `result_image`
2. `before_image`
3. `after_image`
4. `status_md`
5. `session_count`
6. `quota_md`
7. `compare_row_update`（`gr.update(visible=...)`）

规则：

- 空图：`gr.Warning("请先上传一张图，或点一张示例。")`，不改结果。
- 未知风格：拒绝，不调用 API。
- `session_count >= SESSION_LIMIT`：拒绝，提示 `本次会话的 2 次已用完，刷新页面可重新开始。`
- 全局额度用完：拒绝，提示 `今天的试用额度已用完，明天再来。`
- 图片像素 > 1200 万：先等比缩到长边 2048，再交给 `stylize`；不要直接拒绝大图。
- 调用前先 `_consume_quota`，再调用 `stylize.stylize(img, prompt, extra="", mode=mode, style_refs=None)`。
- 成功：`session_count + 1`，显示对照；记录事件。
- `StylizeError`：返回 `None` 结果、隐藏对照、显示中文错误；session_count 不变（允许重试，但全局额度已计一次）。
- 其他异常：统一转成中文提示，不把 traceback 抛到页面。
- 不在回调里写任何图片文件。

### 4.3 示例图与上传

- 示例图路径固定：
  - `assets/samples/style_sample_portrait.jpg`
  - `assets/samples/style_sample_corgi.jpg`
  - `assets/samples/style_sample_lake.jpg`
- 用 `gr.Gallery` 展示，`columns=3`、`height=120`、`allow_preview=False`、`buttons=[]`；点选回调用 `gr.SelectData`。
- 示例图只写上传框；不自动触发生成。
- 上传新图或换示例时，结果图、对照行、状态都复位。

### 4.4 反馈

- `choice` 必须是预设五项之一；空文本允许。
- 文本 `strip()` 后截断到 500 字。
- 追加一行 JSON：`{"ts": "...", "choice": "...", "text": "..."}`。
- 提交按钮只用一次点击，不重复写入；提交后清空文本框。

---

## 五、视觉要求

沿用完整版的色彩，不要做成 Gradio 默认白紫：

```css
--is-bg:#F7F4EE;
--is-card:#FFFFFF;
--is-inner:#FCFAF5;
--is-line:#E8E2D6;
--is-line2:#D9D1C2;
--is-ink:#2E3A44;
--is-ink2:#7A8794;
--is-accent:#3E8CC9;
--is-warm:#E8985A;
```

要求：

- 页面最大宽度 1180px，居中；左右栏间距 28px。
- 卡片圆角 16px，边框 1px，阴影极轻；不要重投影。
- 主按钮用 accent 蓝，高度 44px；次按钮白底。
- 标题使用系统可用的中文黑体/思源黑体回退；正文 15px；行高 1.65。
- 窄屏（≤900px）自动单栏；示例图 3 列变 3 小列或横滑，不能横向溢出。
- 空态不要用大插画，保持干净。
- 隐藏 Gradio 默认 footer；不要隐藏图片下载按钮。

---

## 六、测试要求（必须全部通过）

新增 `tests/test_demo_app.py`，用 `unittest`，至少覆盖：

1. `demo_app` 可 import，且 import 不会启动服务、不会调用 API。
2. 风格白名单正好 5 个；不含 `吉卜力`、`皮克斯`、`迪士尼`、`新海诚`。
3. `_consume_quota` 在临时路径上：第 1 次成功、到 40 次后拒绝；跨日期自动重置。
4. `_validate_inputs`：空图、未知风格、session 超限分别返回中文原因；正常输入返回 `None`。
5. `generate` 成功路径：monkeypatch `stylize.stylize` 返回一张 PIL 图；断言结果非空、session_count +1、对照可见、事件文件写出一行。
6. `generate` 失败路径：monkeypatch 抛 `StylizeError`；断言结果为空、对照隐藏、session_count 不变、错误为中文。
7. 每日额度用完后 `generate` 不调用 API。
8. `submit_feedback` 写入一行 JSON；超长文本截断到 500 字；空选项拒绝。
9. 示例点选返回正确路径，且不调用 API。

禁止在测试中真实请求火山方舟；禁止读取/打印 `.env` 的值。

验收命令：

```powershell
py_compile demo_app.py tests/test_demo_app.py
python -c "import demo_app"
python -m unittest discover -s tests -p "test_*.py"
```

基线：455 用例 / 454 通过 / 1 已知 error（`test_style_lab_mock` 缺 pytest）。新增测试后总数应大于 455，已知 error 仍只有这 1 条。

---

## 七、运行方式

`demo_app.py` 末尾：

```python
if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=7862, share=False, show_error=False)
```

不要用 `share=True`。公网入口由豆包在验收后用独立 tunnel 起，避免把 Gradio 的临时分享逻辑写死在代码里。

---

## 八、交付物

完成后在 `trae_result.md` 写清：

- 新增/修改文件清单
- 三条验收命令的真实输出
- 测试总数、通过数、已知 error
- 是否调用过真实 API（必须是“没有”）
- 本地启动端口与页面截图路径
- 已知问题（没有就写“无”）

不要提交 Git；不要改 `app.py`；不要把 `data/demo_*` 加进版本库。

---

# D0.5 验收修正：只修宽度与空态（不碰功能）

独立验收发现 D0 页面在 1564 视口下实际只有约 **851px** 容器宽，内容行约 **755px**，左栏 333.9px、右栏 393.1px；页面明显偏窄、右边留白过多，和「最大宽 1180px」的视觉目标不符。窄屏 900 下也有同样问题。

本轮**只改 `demo_app.py` 的 `CUSTOM_CSS`**，不改任何组件、回调、额度、测试；不要调用真实 API；不要提交 Git。

## 必改项（按顺序）

1. `.gradio-container` 增加 `width:100%!important;`，保留 `max-width:1180px`。
2. `.demo_cols` 增加 `width:100%!important;`，并把 `align-items:flex-start` 改为 `align-items:stretch!important;`。
3. `.demo_cols > .column` 增加 `min-width:0!important;`，避免列被内容撑开。
4. `.demo_result_col` 设为纵向 flex：`display:flex!important; flex-direction:column!important;`。
5. 无成品时，空态填满右栏：`.demo_result_col:not(:has(.demo_result_img img)) .demo_empty` 增加
   `flex:1!important; display:flex!important; flex-direction:column!important; justify-content:center!important; margin-bottom:0!important; min-height:420px!important;`。
6. `@media (max-width:900px)` 内增加 `.demo_cols > .column{ width:100%!important; }`；空态 `min-height:320px!important;`。

## 验收（必须实测，截图放 `C:\Users\86132\AppData\Local\Temp\trae\screenshots\d05_*.png`）

- 1564 视口：`.gradio-container` 约 1180；`.demo_cols` 约 1084；左栏约 483、右栏约 572；无横向溢出。
- 900 视口：容器 900；内容行约 804；两栏各 804 单栏堆叠；无横向溢出。
- 初始空态和 mock 生成后各截一张 1564、一张 900；成品图、原图/成品对照不能被压扁或裁切。
- `py_compile`、`import demo_app`、全量 `unittest` 仍为 **464 / 463 / 1**。
- 在 `trae_result.md` 追加 `D0.5` 段，写清改动文件、CSS 位置、四条实测数值、截图路径、仍为 0 次真实 API。

不要顺手改标题、文案、风格、额度、反馈逻辑；本轮只修布局。

---

# D0.6 最后一处视觉微调：右栏空态不要撑成整块白卡

D0.5 后实测 1564 初始空态：右栏 `demo_result_col` 被拉到 918px，与左栏同高，但虚线空态只有 420px，下面是约 500px 空白白卡，首屏看起来像没做完。只有这个点需要修。

只改 `demo_app.py` 的 `CUSTOM_CSS`，加一条：

```css
.gradio-container .demo_cols .demo_result_col{
  align-self:flex-start!important;
}
```

- 初始空态右栏应回到约 **480px**，虚线空态 420px，下面不再是一大块白卡。
- 生成后右栏仍由内容自然撑到约 750px，不压扁成品图和对照。
- 900 窄屏仍单栏，右栏约 380px；不要恢复成整列拉伸。
- 不改组件、回调、额度、反馈、测试；不调用真实 API；不提交 Git。
- 验收：1564 初始右栏约 480，生成后约 750；900 初始约 380；无横向溢出；`py_compile` / `import` / 全量单测仍为 **464 / 463 / 1**。
- 在 `trae_result.md` 追加 `D0.6` 段，写实测数值和截图路径。

这是本轮最后一个布局修正；改完就进入公网试用和 Case 页收口，不再拆视觉小步。

---

# D1 真实试用反馈修正：上传压缩、反馈不排队、一句话风格补充、换图不覆盖

## 本轮背景（实测事实，不要改写成猜测）

- 同一张 3.1MB 测试图：本地 7862 上传 **0.19 秒**；Cloudflare 临时隧道上传 **32.09 秒**。主要瓶颈是隧道上行带宽，不是 Gradio 回调。
- 同一张图注入前端压缩后（长边 1280 / JPEG 0.78）：大小约 **446KB**，隧道上传 **6.96 秒**；长边 1600 / 0.82 时约 667KB、10.39 秒。选择 **1280 / 0.78**。
- 反馈提交：本地 **0.13 秒**，隧道 **2.61 秒**；提交本身只追加一行 JSONL，慢在隧道往返。生成进行中时反馈还会排在 Gradio 队列后面，所以必须让反馈绕过队列。
- 用户截图出现「左侧输入是女性示例，右侧成品/原图是男性走廊」：最可能是生成进行中点选了新示例，示例先清空结果，旧生成随后返回又覆盖。需要防止旧请求覆盖新输入，不是换模型。

## 硬边界

- 只允许改 `demo_app.py`、`tests/test_demo_app.py`；追加 `trae_result.md`。
- **不要改** `app.py`、`modules/`、`elements/`、`assets/`，不要提交 Git，不要真实调用 API。
- 仍是 5 个固定基础风格，不新增第 6 个风格，不写品牌名/作者名。
- 所有新增测试必须用 mock；不得把 `data/demo_*` 写入仓库。
- 保持现有 1564 / 900 布局和 D0.6 空态效果，不重做页面。

## D1.1 上传前压缩 + 反馈不排队

1. 在 `demo_app.py` 增加模块级常量 `UPLOAD_JS`（原始字符串），实现：
   - 监听 `document` 的 `change` 事件，捕获阶段；
   - 只处理 `input[type=file]` 且位于 `.upload-container` 内的文件；
   - 图片文件大于 **400KB** 才压缩，避免小图重复编码；
   - 用 `createImageBitmap(file, {imageOrientation: "from-image"})`，失败时回退 `<img>` + `URL.createObjectURL`；
   - 长边最大 **1280px**，用 canvas 转 JPEG，质量 **0.78**；
   - 压缩后文件小于原文件才替换；否则保留原文件；
   - 用 `DataTransfer` 替换 `input.files`，打一个 `dataset.isCompressed` 标记后重新派发 `change`，避免递归；
   - 先 `preventDefault()` + `stopImmediatePropagation()`，压缩完成后再派发；失败时也必须派发原文件，不能把上传卡死；
   - 不读取、不发送任何非图片文件；不引入外部库。

2. `demo.launch(...)` 增加 `js=UPLOAD_JS`，并加 `max_file_size="20mb"` 作为兜底。

3. 上传框下方加一行小字：
   `上传前会自动压缩到长边 1280；原图仅用于本次生成，不长期保存。`

4. 事件队列：
   - `feedback_btn.click(..., queue=False)`；
   - `sample_gallery.select(..., queue=False)`；
   - `input_image.upload(..., queue=False)`；
   - `input_image.clear(..., queue=False)`；
   - `gen_btn` 的生成事件保持默认队列，不要改成 `queue=False`。

5. 测试至少增加：
   - `UPLOAD_JS` 包含 `1280`、`0.78`、`createImageBitmap`、`upload-container`、`DataTransfer` 等关键标记；
   - 小文件不压缩、失败回退的分支若无法在 unittest 跑浏览器，至少用静态断言锁定字符串，不要伪造浏览器结果。

## D1.2 一句话补充：解决「只能选 5 个固定风格」

1. 常量：
   - `EXTRA_MAX = 120`；
   - `EXTRA_BLOCKLIST` 至少包括：`吉卜力`、`宫崎骏`、`皮克斯`、`迪士尼`、`新海诚`、`脱衣`、`裸体`、`色情`、`血腥`。命中时返回中文提示，不调用 API。
   - 新增 `_extra_reason(text)` 与 `_clean_extra(text)`；超长返回提示，正常返回 `strip()` 后截断到 120。

2. 页面左栏改成：
   - `### 01 选一张图`
   - `### 02 选一个基础风格`
   - `### 03 一句话补充（可选）`
   - `### 04 重绘强度`
   - 在风格下拉和强度之间插入：
     ```python
     extra_prompt = gr.Textbox(
         label=None, show_label=False, lines=2, max_lines=3,
         max_length=EXTRA_MAX,
         placeholder="比如：暖色胶片、低饱和、颗粒感、背景更干净",
         elem_id="demo_extra",
     )
     ```
   - 下方说明：
     `先选基础风格，再用一句话补充质感；不用写提示词公式。`
   - 顶部副标题改成能体现补充描述的说法，例如：
     `选一张图，选一个基础风格，再用一句话补充你想要的质感。`

3. `generate` 的**位置参数顺序保持兼容**：
   ```python
   def generate(image, style_name, mode, session_count,
                extra_text="", request: gr.Request = None):
   ```
   现有测试 `generate(img, "水彩", "轻量", 0, None)` 仍可运行；`None` 会被当作空补充。

4. `_validate_inputs(image, style_name, session_count, extra_text="")`：
   - 先校验图片、风格、会话额度；
   - 再校验 `_extra_reason(extra_text)`；
   - 现有三参数测试不变。

5. 生成时：
   ```python
   extra = _clean_extra(extra_text)
   result = stylize.stylize(img, STYLE_PROMPTS[style_name], extra=extra,
                            mode=mode, style_refs=None)
   ```
   成功状态写成例如：
   `完成 · 水彩 · 轻量 · 补充「暖色胶片」 · 9.7 秒`
   （补充最多展示前 18 字，避免状态行太长。）

6. 事件输入改为：
   ```python
   inputs=[input_image, style_dd, mode_radio, session_count, extra_prompt]
   ```
   输出仍保持 7 个。

7. 测试增加：
   - 空补充时 `stylize` 收到 `extra=""`；
   - 正常补充 `"暖色胶片、低饱和"` 原样传给 mock；
   - 超过 120 字被截断或拒绝；
   - `吉卜力` / `新海诚` 被拒绝且 `stylize` 未被调用；
   - 5 个固定风格仍为 5 个，品牌串不出现在 `STYLE_PROMPTS` 中。

## D1.3 换图/点示例后，旧生成不能覆盖新输入

1. 增加轻量的会话 epoch：
   - `_EPOCH_LOCK`、`_SESSION_EPOCHS: dict[str, int]`；
   - `_session_key(request)` 用 `getattr(request, "session_hash", "") or "anonymous"`；
   - `_get_epoch(request)`、`_bump_epoch(request)`。

2. `_pick_sample(evt, request: gr.Request = None)` 与
   `_reset_on_new_image(request: gr.Request = None)`：
   - 有效换图/清空时调用 `_bump_epoch(request)`；
   - 保持原有返回值数量和含义；测试仍可只传一个参数。

3. `generate`：
   - 进入时记录 `epoch = _get_epoch(request)`；
   - API 返回后再次比较；
   - 若 epoch 变了，返回：
     - `result/before/after/compare_row` 用 `gr.skip()`（不要覆盖新图/已清空的结果）；
     - 状态写 `你换了图，这次结果已丢弃，请重新生成。`；
     - `session_count` 不增加；
     - 额度行照常返回；
     - 记录一条失败/取消事件，但不要改 `_log_event` 的字段集合，避免旧测试断言失败（可只记 `ok=False`）。
   - 若 epoch 没变，保持原逻辑。

4. 测试增加：
   - 用 `SimpleNamespace(session_hash="test")`；
   - 让 mock `stylize` 返回前调用 `demo_app._bump_epoch(req)`；
   - 断言返回结果不是 `out_img`，状态包含「换了图」，会话次数不增加；
   - 不要依赖真实浏览器。

## D1.4 示例条最后一处视觉毛刺

当前 1683 截图中，示例图库右侧出现一条竖向滚动条。只加 CSS，不改 `columns` / `height`：

```css
.demo_samples .grid-container{
  grid-template-columns:repeat(3,minmax(0,1fr))!important;
  overflow:hidden!important;
}
.demo_samples .thumbnail-lg,
.demo_samples .thumbnail-item{
  min-width:0!important;
}
```

验收：1440 / 900 下三个示例完整显示、右侧无滚动条、不裁切主体、不改变 120px 高度观感。

## D1.5 验证与交付

1. `py_compile demo_app.py tests/test_demo_app.py`。
2. `python -c "import demo_app"`。
3. 全量 `unittest discover -s tests -p "test_*.py"`，预期在 464 基础上增加 D1 测试；唯一允许的 error 仍是 `test_style_lab_mock` 缺 pytest。
4. 用 Playwright / 浏览器自检（不调用真实 API，用 mock）：
   - 上传 3.1MB 测试图，记录本地与隧道耗时；隧道应从 **32 秒**降到 **15 秒以内**；
   - 点反馈按钮，确认不等待生成队列；
   - 输入补充描述，确认 mock 收到 `extra`，状态行展示补充；
   - 生成中切换示例，确认旧结果不会盖住新输入；
   - 1440 / 900 截图，示例条无滚动条。
5. 在 `trae_result.md` 追加 `D1` 段：改动文件、关键常量、测试数、实测耗时、截图路径、真实 API 次数必须为 **0**。
6. 不要提交 Git；不要改 `app.py` / `modules/` / `elements/`。

## 交付给豆包的验收口径

- 上传压缩必须**真实经浏览器**验证，不能只在 Python 里断言字符串；
- 补充描述必须真实传到 `stylize(..., extra=...)`；
- 反馈必须绕开队列；
- 换图竞态必须可复现地被挡住；
- 任何一项没做到就写 `status: partial`，不要报 success。

---

# U1 主程序元素角色库：工具行排版收口

## 问题（用户截图 + 独立 DOM 实测）

元素角色库顶部现在有三层但关系不清：
- `lib_head`：返回 / 标题 / 采用所选 / 导入元素；
- `elem_jump_row`：搜索框 / 定位 / 排序 Radio；
- `elem_filter_row`：来源 / 全部。

实测 1932 视口：排序 Radio 的 `fieldset` 是 **158×97**，两个选项被迫竖排成一块高卡片；来源行的 `sec_note` 占 **1454px**，把下拉推到最右侧，中间留下大块空白。视觉上就是按钮、排序、来源三套控件散在右上角。

## 只改这些

- 允许改 `app.py` 的元素库组件排列与 CSS；允许追加 `trae_result.md`。
- 不改 `modules/`、`elements/`、`demo_app.py`；不调用真实 API；不提交 Git。
- 不改 Gallery 的 `columns` / `height`，不改元素数据。

## 目标结构

1. 第一行 `lib_head` 保持：返回 / 标题 / 采用所选 / 导入元素。
2. 第二行 `elem_jump_row` 只放：搜索框（占满剩余宽度）+「🔍 定位」。
3. 新增第三行 `elem_tools_row`，从左到右：
   - `排序` 小标签；
   - 排序 Radio（名字 / 最近更新，必须**横向**）；
   - `来源` 小标签；
   - 来源 Dropdown（全部 / 有来源 / 未记录，固定约 150px）。
4. 删除原 `elem_filter_row`，或保留组件但移入 `elem_tools_row`；事件绑定 `elem_sort.change` / `elem_filter.change` 的参数不能变。
5. 630 / 900 窄屏允许换行，但不得重叠、不得出现超宽空白、不得让排序重新竖排。

## CSS 参考（必须按实际 DOM 校准）

```css
#elem_browser_view .elem_jump_row{
  flex-wrap:nowrap!important; gap:8px!important; align-items:center!important;
}
#elem_browser_view .elem_jump_row > .block:first-child{
  flex:1 1 auto!important; min-width:0!important;
}
#elem_browser_view .elem_tools_row{
  gap:8px!important; align-items:center!important; flex-wrap:wrap!important;
}
#elem_browser_view .elem_tools_row .sec_note{
  flex:0 0 auto!important; width:auto!important; margin:0!important;
  white-space:nowrap!important;
}
#elem_browser_view .elem_tools_row fieldset{
  min-width:0!important; padding:2px!important; background:var(--is-inner)!important;
}
#elem_browser_view .elem_tools_row fieldset .wrap{
  display:flex!important; flex-direction:row!important;
  align-items:center!important; gap:2px!important;
}
#elem_browser_view .elem_tools_row fieldset label{
  padding:4px 8px!important; white-space:nowrap!important;
}
#elem_browser_view .elem_tools_row .form{
  flex:0 0 150px!important; min-width:0!important;
}
@media (max-width:1100px){
  #elem_browser_view .elem_jump_row{flex-wrap:wrap!important;}
  #elem_browser_view .elem_jump_row > .block:first-child{flex:1 1 100%!important;}
}
```

- 排序 Radio 的 `fieldset` 预期高度约 **40–46px**，不再是 97px 高卡。
- `来源` 和下拉紧挨在工具行左侧，不再被推到最右。
- 1932 视口下，搜索行与工具行之间不要出现过大的空白；图库应紧接工具行。

## 验收

- 1932 截图：第一行、搜索行、工具行、图库四段清晰；排序横向；来源在左侧。
- 900 / 630 截图：控件换行但不重叠，无横向溢出；排序仍横向。
- `py_compile app.py`、`import app` 通过；全量单测保持 **472 / 471 / 1**。
- 不调用真实 API；在 `trae_result.md` 追加 U1 段，写改动位置、实测尺寸和截图路径。

---

# D2 Demo 风格渲染质量重做：风格参考图 + 彻底允许改姿势

## 问题（用户实测）

用户用「格温 · 青蛙皮肤」做国风工笔，补充写“换姿势、红色为主、国风气息浓厚”，结果只换了颜色和质感，姿势没变；并怀疑所有风格都会变成国画/水墨。当前代码有三个直接原因：

1. `demo_app.py` 生成时写死 `style_refs=None`，没有使用 `style_library/_builtin/<风格>/refs/` 里已有的风格样图；
2. `modules/stylize.py` 的轻量模板明确要求“保持基本形态与位置不变”，彻底模板也仍要求“保留主要构图结构”，所以姿势请求被模板压住；
3. 五个风格只有五句文本提示，缺少“必须改变造型语言，不要只做滤镜调色”的强约束，也缺少风格间的互斥描述。

## 边界

- 允许改 `demo_app.py`、`modules/stylize.py`、`tests/test_demo_app.py`；必要时改 `tests/test_style_refs_v62.py` 的期望字符串。
- **不改** `app.py`、`elements/`；不改 5 个基础风格数量；不写品牌/作者名；不调用真实 API；不提交 Git。
- 不新增 UI 步骤；不把 Demo 改成自由提示词产品；补充描述仍最多 120 字。

## D2.1 改 `modules/stylize.py` 的两段模板

保持函数签名、`{style}` / `{extra}` 占位、`PROMPT_TEMPLATE_LIGHT` / `PROMPT_TEMPLATE_DEEP` 名称不变；`test_style_refs_v62` 仍然用常量拼期望值即可。

轻量模板必须表达：
- 保留输入图构图、主体位置、姿势与镜头；
- 但要做**完整画风转译**，不是只调色/加滤镜；
- 重构造型语言、线条/笔触、材质、色彩体系、光影与空间层次；
- 保留角色身份与核心元素；
- 严格遵循所选风格，不要把所有风格统一成水墨/国画。

彻底模板必须表达：
- 以输入图角色与元素为依据，做**大胆重绘**；
- 保留角色身份、面部特征、发型、服装轮廓和标志性元素；
- **允许改变姿势、肢体动作、朝向、镜头、构图和背景**；
- 按用户补充重新组织画面；
- 必须改变造型语言与笔触/材质，不要只换颜色；
- 保留“大胆”“彻底”这类测试会匹配的词；
- 不要混入其他风格。

## D2.2 Demo 使用风格参考图

1. `demo_app.py` 引入 `style_lab`，新增：
   ```python
   STYLE_REF_LIMIT = 2

   def _style_refs(style_name):
       try:
           paths = style_lab.get_style_refs(style_name, limit=STYLE_REF_LIMIT)
           return [str(p) for p in paths]
       except Exception:
           return []
   ```
   如果 `style_lab` 的返回类型不是路径，按实际实现转换；失败必须返回 `[]`，不能阻断生成。
2. `generate` 中：
   ```python
   refs = _style_refs(style_name)
   result = stylize.stylize(..., style_refs=refs)
   ```
   不再写死 `style_refs=None`。
3. 状态行加参考图数量，例如：
   `完成 · 国风工笔 · 彻底 · 参考图 2 张 · 补充「……」 · 9.7 秒`
4. 测试：
   - 五个基础风格都能取到 **1–2 张**参考图；
   - mock `stylize` 收到的 `style_refs` 非空且不超过 2；
   - `_style_refs` 异常时返回 `[]`，生成仍可走 mock。
5. 不改 `characters/`、`elements/`、`assets/`；引用图只在 `style_library/_builtin/` 中已有文件。

## D2.3 彻底模式与姿势提示

1. `MODE_CHOICES` 仍为 `["轻量", "彻底"]`，但 UI 文案改为：
   - `轻量：保留姿势和构图，只换画风`
   - `彻底：允许改姿势、构图和场景`
2. 新增 `_wants_composition(extra)`，命中词至少包括：
   `姿势`、`动作`、`转身`、`站姿`、`坐姿`、`躺`、`构图`、`镜头`、`场景`、`换一个动作`。
3. `_validate_inputs(..., mode="轻量")` 增加可选参数：
   - 轻量 + 补充明确要求改姿势/构图 → 返回：
     `补充里提到换姿势/构图；请把「04 重绘强度」切到「彻底」再生成。`
   - 彻底模式不拦截。
   - 现有三参数测试保持兼容。
4. `generate` 将 `mode` 传入 `_validate_inputs`；错误时不得扣额度、不得调用 `stylize`。
5. 测试新增：轻量 + `"换一个姿势"` 被拦截、`stylize` 未调用；彻底 + 同一句可继续走到 mock。

## D2.4 五个风格提示词分别强化

`STYLE_PROMPTS` 仍是 5 个非品牌名，逐项加“造型语言 + 材质/笔触 + 明确排除项 + 高雅/质量”约束，例如：

- 古典油画：厚涂/可见笔触/罩染/博物馆级；排除平涂动漫、3D、国画水墨；
- 国风工笔：细笔勾勒/矿物颜料/绢本设色/留白/高雅克制；排除油画厚涂、3D、动漫平涂；
- 水彩：透明叠色/湿画法/纸纹/边缘扩散；排除厚涂油画、硬边数字插画；
- 电影感：电影剧照/宽画幅/冷暖对比/体积光/真实镜头；排除插画线稿、纸张笔触；
- 赛博朋克：霓虹/湿地反光/高对比/未来城市；排除传统水墨、古典油画。

所有提示词仍不得出现品牌名/作者名。每个提示词要能通过 `test_style_whitelist` 的品牌扫描。

## D2.5 验收

- `py_compile`、`import demo_app`、全量 `unittest`；预期在 472 基础上增加 D2 测试；唯一允许 error 仍是 `test_style_lab_mock` 缺 pytest。
- mock 交互：国风工笔 / 彻底 / 补充“换姿势、红色为主、国风高雅”能走到 `stylize`，且 `extra` 与 `style_refs` 都非空；轻量 + 同一句被拦截。
- 浏览器实测 1564 / 900 布局不退化；补充框、模式说明、状态行可见。
- **不调用真实 Seedream**；真实 A/B 由豆包在得到用户确认后单独执行。
- 在 `trae_result.md` 追加 D2 段：改动文件、参考图数量、测试数、mock 结果、真实 API 0 次；任何一项没做到写 `status: partial`。

## 给豆包的真实 A/B 验收计划（先不执行）

拿到 D2 代码后，用 `elements/格温.png` 做同一输入的五组测试：
1. 国风工笔 / 彻底 / “换一个姿势，红色为主，国风高雅但保留角色特征”；
2. 古典油画 / 彻底 / 只写质感与光线；
3. 水彩 / 彻底；
4. 电影感 / 彻底；
5. 赛博朋克 / 彻底。
每组检查：姿势是否真的可改、是否只换颜色、是否串成国画、角色身份是否保留、参考图是否被误抄。真实调用前先向用户确认次数与额度。

---

# D3 Demo 参考图净化：整幅画 → 质感卡（代码待 Trae）

status: assets-ready, code-not-started, real-api 0

## 为什么要做

D2 已经把 `style_library/_builtin/<风格>/refs/` 的参考图接进 Demo，但现有参考图不是“纯风格样本”，而是带主体的整幅画：

- 国风工笔：竹鸟、牡丹白鸽；
- 古典油画：伦勃朗式人物肖像；
- 水彩：山水、河石；
- 电影感：咖啡馆人像、暮色人像；
- 赛博朋克：城市天际线、霓虹街道。

模型即使收到“不要照抄”的提示，也容易把鸟、花、人脸、山水或城市一起带进结果；这比“参考图数量少”更接近用户看到的“只换色 / 串成国画”的风险来源。D3 不调用真实 API，只把参考图变成**去主体的质感卡**，保留颜色、笔触、材质、光影。

## 已完成的资产（豆包，非代码）

已在以下目录各生成 2 张 512×512 JPEG 质感卡，`refs/` 原图未改动：

- `style_library/_builtin/古典油画/texture_cards/001.jpg`、`002.jpg`
- `style_library/_builtin/国风工笔/texture_cards/001.jpg`、`002.jpg`
- `style_library/_builtin/水彩/texture_cards/001.jpg`、`002.jpg`
- `style_library/_builtin/电影感/texture_cards/001.jpg`、`002.jpg`
- `style_library/_builtin/赛博朋克/texture_cards/001.jpg`、`002.jpg`

裁切原则：避开人脸、人物、鸟、白鸽等主体；保留纸纹、绢色、矿物颜料、油彩厚涂、水彩晕染、虚化灯光、霓虹反光等质感。

## D3.1 改 `demo_app.py` 的 `_style_refs`

当前函数直接返回 `style_lab.get_style_refs(...)`。改成：

```python
def _style_refs(style_name: str) -> list:
    """优先取去主体质感卡；没有则回退到原风格参考图。"""
    try:
        refs = style_lab.get_style_refs(style_name, limit=STYLE_REF_LIMIT)
        for ref in refs:
            card_dir = Path(ref).parent.parent / "texture_cards"
            cards = sorted(card_dir.glob("*.jpg"))[:STYLE_REF_LIMIT]
            if cards:
                return [str(p) for p in cards]
        return [str(p) for p in refs]
    except Exception:
        return []
```

要求：
- 仍最多 2 张；
- 没有 `texture_cards/` 时，行为与 D2 完全一致；
- 不改变 `generate` 的调用方式，不改变状态行格式；
- 不读取 `elements/`、不调用真实 API。

## D3.2 改 `modules/stylize.py` 的参考图说明

当前追加句是“另附 N 张同风格样图……不得把样图中的具体人物、建筑、文字、构图照搬进结果”。改成：

```text
另附 {N} 张同风格质感参考图，只提取其色彩方案、笔触/材质、光影与画面质感；
这些图只作风格样本，不得把其中的具体人物、动物、花鸟、建筑、文字或构图照搬进结果；
主体仍以输入图为准。
```

要求：
- 保留 `另附`、`只提取其色彩方案`、`不得把` 等测试可匹配词；
- 不出现品牌名/作者名；
- 只改这段拼接，不改模板主体、签名和 `image` 数组顺序。

## D3.3 测试与验收

- `py_compile`、`import demo_app` 通过；
- 全量 `unittest` 维持 **481 / 480 / 1**（或新增 D3 测试后相应增加；唯一 error 仍是 `test_style_lab_mock` 缺 pytest）；
- 五个风格的 `_style_refs` 都返回 1–2 张，且路径都含 `texture_cards`；
- mock 生成状态仍为 `参考图 2 张`，`stylize` 收到的 `style_refs` 非空且 ≤2；
- 临时移除/重命名某个 `texture_cards` 目录时，该风格回退到 `refs/`，生成不报错；
- 真实 Seedream **0 次**；真实五风格 A/B 仍由用户确认后另跑。

## 边界

- 不改 `app.py`、`elements/`、`assets/`；
- 不改 `refs/` 原图，不改变 5 个风格数量；
- 不新增 UI 步骤，不把 Demo 改成自由提示词产品；
- 不提交 Git；在 `trae_result.md` 追加 D3 段，写资产数量、回退测试和真实 API 0 次。


---

# D4 产品闭环（先做 D4.1，不碰模型/服务器）

status: task-written, code-not-started, real-api 0

## 总体拆分

- **D4.1 结果闭环 + 风格门禁**：让试用版像一个完整动作，而不是“生成完就没了”。
- **D4.2 元素风格化**：把模型相对擅长的小元素做成第一个可记忆特点。
- **D4.3 新模型接入验证**：等 D4.1/D4.2 稳定后，再接一个较新的图生图模型做真实对照；此前不动模型。

本轮只做 **D4.1**。

## D4.1 目标

用户完成一次生成后，能明确地：保存成品、保存原图/成品对比、知道这次用了什么风格和强度、失败后知道怎么重试；公开 Demo 不再展示当前明显不稳定的风格。

## D4.1.1 公开风格门禁

- 保留 `STYLE_PROMPTS` 的 5 个风格，内部测试仍可调用。
- 新增 `PUBLIC_STYLE_CHOICES = ["古典油画", "水彩", "电影感", "赛博朋克"]`，Demo 下拉框只展示这 4 个。
- `国风工笔` 暂不进公开下拉；在代码里保留，等新模型接入后再做 beta/恢复。
- `DEFAULT_STYLE` 仍为 `水彩`；`STYLE_CHOICES` 可继续给内部测试用。
- 页面文案不要写“5 个风格”，改为“4 个基础风格（国风工笔内测中）”；不要在公开页出现“beta”营销词。
- 测试：公开下拉恰好 4 项、默认水彩、内部 `_style_refs("国风工笔")` 仍可用。

## D4.1.2 显式“保存成品”和“保存对比图”

当前 `result_img` 有 Gradio 下载图标，但不够显眼；增加两个明确入口：

1. `gr.DownloadButton("保存成品", visible=False, elem_id="demo_save_result")`
2. `gr.DownloadButton("保存对比图", visible=False, elem_id="demo_save_compare")`

行为：
- 生成成功后才显示；换图、清空、失败、额度不足时隐藏。
- “保存成品”直接返回结果图临时文件。
- “保存对比图”用 PIL 合成一张横向对照图：左侧原图、右侧成品，顶部写 `Image Studio · {风格} · {模式}`，底部小字 `原图 / 成品`；不写用户补充原文，不写日期和 key。
- 合成图最长边不超过 2400；JPEG 92；失败时返回 `gr.update()` 并给状态提示，不抛异常。
- 临时文件放 `tempfile.gettempdir()/image_studio_demo/`；每次导出前清理 24 小时前的旧文件；不得写入 `data/`、`elements/`、`assets/`。
- 导出不扣额度、不写 `demo_events.jsonl`。

## D4.1.3 失败/重试闭环

- 生成失败时，状态里给出“可直接再点一次生成”，不自动重试、不自动扣额度。
- 增加一个 `gr.Button("用同样设置再试一次", visible=False, elem_id="demo_retry")`：只在失败后显示，点击后复用当前图、风格、强度、补充，走原 `generate`；成功后隐藏。
- 轻量 + 姿势词的拦截提示保持不变；拦截时重试按钮不显示。
- 不在生成中禁用上传（现有 epoch 机制保留）。

## D4.1.4 结果信息与页面收口

- 成功状态行保持现有格式，可补一个“可保存成品/对比图”的短提示，不改变测试匹配词。
- 右栏空态、成功态、失败态三态明确；失败时结果图不残留旧图。
- 不新增强制引导、弹窗、wizard、锁 Tab。
- 不改变 7862 启动方式和上传压缩逻辑。

## 测试要求

- `py_compile`、`import demo_app` 通过。
- 全量 `unittest` 从 **484** 增加到约 **489–492**，唯一已知 error 仍是 `test_style_lab_mock` 缺 pytest。
- 新增测试至少覆盖：
  1. 公开风格恰好 4 个，不含国风工笔；内部仍可取国风参考图。
  2. 成功生成后两个 DownloadButton 可见；失败/换图/清空后隐藏。
  3. `export_compare` 生成的文件存在、可打开、尺寸 ≤2400、原图/成品都在。
  4. `export_compare` 缺图时返回空更新，不抛异常。
  5. 导出不改变 `session_count`、不写事件、不扣额度。
  6. 失败后重试按钮可见；重试走 `generate`，成功后隐藏。
- **real_api: 0 次**；不调用 `stylize` 真实接口。
- 不改 `app.py`、`modules/stylize.py`、`elements/`、`assets/`、`style_library/`、`data/` 运行态。
- 在 `trae_result.md` 追加 D4.1 段，写文件、测试数、截图和真实调用 0 次。

## 验收口径

D4.1 完成后，用户在本地 7862 上应能完整走完：上传/示例 → 选 4 个稳定风格之一 → 选轻量/彻底 → 可选补充 → 生成 → 看原图/成品 → 保存成品/保存对比图 → 失败时一键重试。页面不展示已知不稳定的国风工笔；不接服务器、不接新模型。

