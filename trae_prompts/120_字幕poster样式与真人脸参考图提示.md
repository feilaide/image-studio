# 120 — 字幕 `poster` 大字样式 + 字幕居中/字号按高度 + 真人脸参考图提示（P4 首轮真出图发现 F8/F9）

> P4 三例真出图验收（`docs/P4三例真出图验收_20261231.md`）发现：
> - **F8 字幕样式偏素、偏小偏左**：7/7 张都是「底部半透明黑条 + 白字」；`modules/caption.py::draw_caption` 的 `base_font_size = max(24, min(64, w0 // 14))`——2848 宽的 16:9 宣传图字只有 64px；`_draw_subtitle_bar` 里 `text_x = (w0 - max_text_w) // 2` 是「85% 文本框的左边缘」，多行文字**左对齐** → 观感小又偏左；宣传图（例 2）没有「海报大字」这种样式可选。
> - **F9 真人脸梗没有出口**：例 1 用户要「牢大脸反差」——合规红线不自动换真人脸，但计划卡只写了「路线：美感大片（不硬做梗）」，**没告诉用户想要真人脸反差该怎么做**。
> 本任务（纯离线）：caption 新样式 `poster`（无黑条、大号白字粗黑描边、水平居中贴底）、修 subtitle 字号/居中、分镜可选 caption_style、计划卡加一行参考图提示。
> 不真调 API、不 commit / 不 push。依赖 119 已验收。

---

## 0. 事实锚点

- `modules/caption.py`：`draw_caption(img, text, style="subtitle", font_path=None)`（115 起；139 行 `base_font_size = max(24, min(64, w0 // 14))`；142–149 行分派 subtitle/bar → `_draw_subtitle_bar`、bubble、free，其他回落 subtitle）；`_draw_subtitle_bar`（152–184 行：黑条高 = 文字高+24、`text_x=(w0 - int(w0*0.85))//2`、`_draw_outlined_text` 每行 x 固定 → 左对齐）；`_draw_outlined_text(draw, xy, lines, font, fill, outline, outline_width, line_spacing=6)`（88 起，xy=左上角）。
- `agent/runtime.py::_handle_series`：788 行 `caption_style = str(shot.get("caption_style") or "subtitle")` → 796 行 `caption_mod.draw_caption(image, caption, style=caption_style)`。117 已让 `_clean_shots` 透传 `caption_style`（白名单 poster/subtitle/bubble/free）。
- `agent/ui.py::_brief_from_intent`：1307 行 `caption_style="subtitle"`（单张 brief 的字幕样式）。
- `agent/series_director.py`：`SERIES_SYSTEM`（117 后含 style_lock / caption_style 字段说明）；`_rule_shots`（规则版分镜，目前每项 title/visual/caption）。
- `agent/ui.py::format_plan(card)`（604–666 行）：lore 卡（609–613）→ concept 块（614–629）→ `**计划**`（630）。
- 现状测试数：119 验收后的全量数，唯一已知 error `test_style_lab_mock`。

---

## 1. `modules/caption.py`：新样式 `poster` + subtitle 修字

1. `draw_caption` docstring 的 style 列表加：
   - `"poster"` — 海报大字：**无黑条**，白字粗黑描边，水平居中、贴在画面下方（距底约 5% 高），最多 2 行；适合宣传图/封面/大字报。
2. `draw_caption` 分派：`style == "poster"` → `_draw_poster_text(img, text, font)`（新函数，字体沿用传入的 `font`？poster 需要更大字号——**在 draw_caption 里单独算 poster 字号**：`poster_font = ImageFont.truetype(str(fp), max(48, min(150, int(h0 * 0.085))))` 传给 `_draw_poster_text`）。
3. `_draw_poster_text(img, text, font)`：
   - `lines = _wrap_text(text, font, int(w0 * 0.86))[:2]`（超出 2 行截断并在第二行尾加「…」）；
   - 行高 `line_h = bbox("测试")高`，总高 = n×line_h + (n-1)×`int(font.size*0.18)`；
   - 逐行**水平居中**：`lw = draw.textlength(line, font=font); x = int((w0 - lw) / 2)`（注意 `draw.textlength` 返回的是像素宽）；y 从 `h0 - int(h0*0.05) - 总高` 起；
   - 描边：`outline_width = max(3, font.size // 10)`，白字 `(255,255,255)`、黑边 `(0,0,0)`；不改原图以外的像素（无黑条、无底色块）。
4. `_draw_subtitle_bar` 修两处：
   - 字号：subtitle/bar 时在 `draw_caption` 里单独造 `sub_font = ImageFont.truetype(str(fp), max(28, min(72, int(h0 * 0.045))))`（宽图不再被 `w0//14` 卡死在 64）；
   - 居中：把 `text_x` 的整块左对齐改成**逐行居中**（`lw = draw.textlength(line, font=font); x = int((w0 - lw) / 2)`，逐行 `_draw_outlined_text(draw, (x, y), [line], …)`），黑条宽度/高度逻辑不动。
5. bubble / free 字号、画法不动（避免动老测试）。

## 2. 让 `poster` 真的被用上

1. `agent/series_director.py::SERIES_SYSTEM`：输出项加 `"caption_style":"subtitle 或 poster（封面/宣传/大字报/金句用 poster；日常吐槽字幕用 subtitle）"`；规则加一句「封面/收尾金句优先 poster，其余 subtitle」。
2. `_rule_shots`（规则版）：第 1 张（封面）`caption_style="poster"`，其余 `"subtitle"`（加进每项 dict；`_clean_shots` 117 已做白名单，缺省 subtitle）。
3. `agent/ui.py::_brief_from_intent` 1307 行：
   ```python
   caption_style = "poster" if kind in ("create", "meme") and any(w in goal for w in ("宣传", "海报", "封面")) else "subtitle"
   ```
   （例 2 类「宣传图」单张会走 poster；例 1 仍 subtitle；mock 默认不变时旧测试注意同步。）

## 3. 计划卡提示：真人脸反差怎么加（F9）

`agent/ui.py::format_plan`：仅在 `lore` 有 title 时（即命中了梗卡），在 concept 块之后、`**计划**` 之前插一行：

```
> 💡 想加真人/明星脸或某个特定人物的反差梗：自己上传那张脸的参考图后再提需求（走参考生成；产品不自动给真人换脸）。
```

- 没有 lore 的普通计划卡不显示（别污染风格化/人像计划）。
- 不改 `format_summary`（119 已占末尾 warning 行）。

## 4. 测试

- `tests/test_caption_local.py` 增：
  1. `draw_caption(img, "大战一触即发", style="poster")`：返回图尺寸 == 原图；与原图 diff 像素数 > 0。
  2. poster 无黑条：原图纯白 1024×576 → poster 后**底边 4px 行**（`y=h-3`）像素仍全白（或与原图相同）；subtitle 同图底边行会变黑（改动前后对比）。
  3. poster 居中：diff 像素的水平重心 `cx` 满足 `abs(cx - w/2) < w * 0.06`。
  4. subtitle 居中（新行为）：`_draw_subtitle_bar` 后文字 diff 像素水平重心同样在 `w/2 ± w*0.06`（旧实现会明显偏左）。
  5. subtitle 字号按高度：h=576 时文字 diff 高度 > 旧值 24px？——用「diff 像素包围盒高度 ≥ 28」这种稳妥断言即可（别写死像素）。
  6. 空文本仍原样返回；未知 style 仍回落 subtitle 行为（`draw_caption(img, "x", style="xxx")` 与 subtitle 结果一致）。
- `tests/test_series_director*.py`：规则版 `make_shots(mock=True, count=3)` → 第 1 张 `caption_style == "poster"`、其余 `"subtitle"`；`_clean_shots` 里非法 caption_style（如 `"huge"`）→ 落空/`"subtitle"`。
- `tests/test_ui*.py`：
  7. `_brief_from_intent`：intent（create、goal 含「宣传图」）→ `brief.caption_style == "poster"`；goal 普通（「做一张猫猫梗图」）→ `"subtitle"`。
  8. `format_plan(card)`：card 有 `lore={title:…}` → 输出含「自己上传那张脸的参考图」；无 lore → 不含。
- `tests/test_runtime`（可并入 119 的组图测试）：mock 组图（3 张、每张有 caption）跑完 → 第 1 张成品 `shots[0]["caption_style"] == "poster"`，`draw_caption` 被以 poster 调用（可 monkeypatch 断言调用参数）。
- 全量 `unittest discover`（预期 119 之后 + 新增，唯一已知 error 仍 `test_style_lab_mock`）+ `py eval\agent_eval.py --mock --out-root %TEMP%\acc120\out --report-root %TEMP%\acc120\rep` → 3/3。

## 5. 约束

- **不真调 API**；不改 `eval/`；不改 `app.py`；不碰 `outputs/`、`runs/`、`data/last_refresh.txt`、`data/meme_db.json`。
- 现有 `test_caption_local.py` 老断言若因居中/字号变化失败（比如按旧左对齐坐标断言）→ 改断言为「居中/包围盒」口径，不要删测试。
- 不 commit / 不 push。完成后写 `trae_result.md`：改动文件、测试数（前→后）、eval 3/3、poster/subtitle 两张对照图的自检说明（尺寸/重心/底边像素实测值）。
