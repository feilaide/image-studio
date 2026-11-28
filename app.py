"""Image Studio 主程序：本地浏览器界面，启动后自动打开网页。"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import gradio as gr
from PIL import Image

from modules import ark_client, ark_chat, stylize, meme, meme_single, caption, trending, elements, style_lab
from modules.ark_client import ArkVisionError
from modules.color_adjust import adjust
from modules.meme import MemeError
from modules.stylize import StylizeError

BASE_DIR = Path(__file__).parent
OUTPUTS_DIR = BASE_DIR / "outputs"
PRESETS = json.loads((BASE_DIR / "presets" / "filters.json").read_text(encoding="utf-8"))
MEME_TEMPLATES = json.loads((BASE_DIR / "presets" / "meme_templates.json").read_text(encoding="utf-8"))
KEYS = ["brightness", "contrast", "saturation", "temperature", "sharpness", "vignette"]

# 风格库：启动时 ensure_lab() 确保目录 + 内置迁移（延迟到 Blocks 构建时）


# ============================================================
# 智能调色
# ============================================================

def process_image(img, *values):
    if img is None:
        return None
    return adjust(img, **dict(zip(KEYS, values)))


def apply_preset(name, img):
    p = PRESETS[name]
    slider_values = [gr.Slider(value=p[k]) for k in KEYS]
    out = adjust(img, **p) if img is not None else None
    return slider_values + [out]


def save_image(img):
    if img is None:
        return "请先上传并处理图片"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    path = OUTPUTS_DIR / f"adjust_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"已保存：{path}"


def ai_auto_tune(img):
    """一键 AI 自动调色。失败时保留滑块和结果图，只更新诊断框。"""
    if img is None:
        gr.Warning("请先上传图片")
        raise gr.Error("请先上传图片再执行 AI 自动调色")
    try:
        params = ark_client.analyze_image(img)
    except ArkVisionError as e:
        no_change = [gr.update() for _ in range(6)]
        return no_change + [gr.update(), f"❌ AI 自动调色失败：{e}"]

    slider_values = [params[k] for k in KEYS]
    result = adjust(img, **{k: params[k] for k in KEYS})
    diagnosis = f"🩺 {params['诊断']}\n🎨 建议滤镜：{params['建议滤镜']}\n📊 参数：brightness={params['brightness']}, contrast={params['contrast']}, saturation={params['saturation']}, temperature={params['temperature']}, sharpness={params['sharpness']}, vignette={params['vignette']}"
    return slider_values + [result, diagnosis]


def reset_on_clear(img):
    """清空上传图片时，AI 诊断框也同步清空。"""
    if img is None:
        return ""
    return gr.update()


# ============================================================
# 风格渲染
# ============================================================

def stylize_image(img, style_name, mode, extra):
    if img is None:
        gr.Warning("请先上传图片")
        raise gr.Error("请先上传图片再执行风格渲染")
    try:
        style_prompt = style_lab.get_style_prompt(style_name)
    except style_lab.StyleLabError as e:
        gr.Warning(str(e))
        return gr.update(), f"❌ 风格不存在：{e}"
    try:
        result = stylize.stylize(img, style_prompt, extra=extra or "", mode=mode)
    except StylizeError as e:
        gr.Warning(str(e))
        return gr.update(), f"❌ 风格渲染失败：{e}"
    return result, f"✅ 已生成「{style_name}」风格（{mode}模式）"


def send_to_color(img):
    """把结果图送到智能调色 Tab 并自动切换。"""
    return img, gr.update(selected="color")


def save_stylize(img, style_name):
    if img is None:
        return "请先生成风格化结果再保存"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    safe_style = style_name.replace("/", "_").replace("\\", "_") or "风格"
    path = OUTPUTS_DIR / f"stylize_{safe_style}_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"已保存：{path}"


# ============================================================
# 梗图工坊
# ============================================================

def upload_character(img, name):
    """上传角色定妆图到 characters/ 目录。返回 (状态, meme_role dropdown update)。"""
    if img is None:
        return "请先上传角色定妆图", gr.update()
    if not name or not name.strip():
        return "请填写角色名称", gr.update()
    try:
        path = meme.save_character(img, name.strip())
    except Exception as e:
        return f"❌ 保存角色失败：{e}", gr.update()
    chars = meme.list_characters()
    update = gr.update(choices=chars, value=chars[0] if chars else None)
    return f"✅ 已保存角色：{path}", update


# —— 设计区辅助函数 ——

def _gr_files_to_pil_list(files) -> list[Image.Image]:
    """把 gr.File / gr.Gallery 回调值统一转成 list[PIL.Image]。

    兼容 Gradio 6.x 默认 filepath 字符串、FileData(.path)、os.PathLike、
    bytes/bytearray、带 .read() 的类文件对象、以及 PIL.Image。
    非列表先归一为单元素列表；逐项 try/except，单坏项跳过不影响其他。
    """
    import io
    result: list[Image.Image] = []
    if not files:
        return result
    raw = files if isinstance(files, (list, tuple)) else [files]
    for item in raw:
        try:
            if isinstance(item, Image.Image):
                result.append(item.copy())
            elif isinstance(item, (bytes, bytearray)):
                with Image.open(io.BytesIO(item)) as im:
                    result.append(im.copy())
            elif hasattr(item, "read") and not isinstance(item, (str, bytes)):
                # 类文件对象：先读成 bytes 再包装（避免 Image.open 直接读不可重放）
                data = item.read()
                if isinstance(data, bytes):
                    with Image.open(io.BytesIO(data)) as im:
                        result.append(im.copy())
            else:
                # str / PathLike / FileData：统一取 .path（FileData.path 属性）或自身当路径
                path = getattr(item, "path", item)
                with Image.open(path) as im:
                    result.append(im.copy())
        except Exception:
            continue
    return result


def _pil_to_data_url(img: Image.Image, fmt: str = "JPEG", quality: int = 90) -> str:
    """把 PIL.Image 转成 data URL（给方舟 chat/completions 多模态 image_url 用）。"""
    import base64, io
    buf = io.BytesIO()
    img.convert("RGB").save(buf, fmt, quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = "image/jpeg" if fmt.upper() == "JPEG" else "image/png"
    return f"data:{mime};base64,{b64}"


def _design_ai_prompt(kind: str, refs, current_prompt: str, extra: str) -> str:
    """统一方舟 chat 写提示词。kind 取值：'role'/'scene'/'elem'。

    带参考图时走多模态（extra_user_content 含 image_url）；
    没参考图时纯文本。返回写好的 prompt（空字符串表示失败）。
    """
    KIND_LABEL = {
        "role": "角色定妆图",
        "scene": "场景背景图",
        "elem": "梗元素图",
    }
    kind_cn = KIND_LABEL.get(kind, kind)

    system_prompt = (
        f"你是一位专业的 Seedream 4.0 提示词写手。用户要生成【{kind_cn}】，"
        "请用中文输出一段 80-150 字的详细画面描述，"
        "包含：主体形象/环境、风格、关键细节、光线氛围、镜头视角。"
        "只输出 prompt 正文，不要解释、不要 Markdown、不要 JSON。"
    )

    user_prompt = ""
    if current_prompt and current_prompt.strip():
        user_prompt += f"用户原来的想法（可以修正、可以保留核心）：{current_prompt.strip()}\n"
    if extra and extra.strip():
        user_prompt += f"补充描述：{extra.strip()}\n"
    if not user_prompt.strip():
        user_prompt = "没给参考方向，直接根据参考图的风格写一段高质量 prompt。"

    # 多模态：参考图 → data URL
    pil_list = _gr_files_to_pil_list(refs)
    extra_content = None
    if pil_list:
        extra_content = [
            {"type": "image_url", "image_url": {"url": _pil_to_data_url(pil_list[0])}}
        ]

    result = ark_chat.call_ark_chat(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        extra_user_content=extra_content,
    )
    if not result:
        # 失败兜底：把 current_prompt + extra 拼一起返回
        return (current_prompt or "") + (f"｜{extra}" if extra else "")
    return result.strip()


def _role_ai_prompt(refs, current_prompt: str, extra: str) -> str:
    return _design_ai_prompt("role", refs, current_prompt, extra)


def _scene_ai_prompt(refs, current_prompt: str, extra: str) -> str:
    return _design_ai_prompt("scene", refs, current_prompt, extra)


def _elem_ai_prompt(refs, current_prompt: str, extra: str) -> str:
    return _design_ai_prompt("elem", refs, current_prompt, extra)


def _design_gen(prompt: str, refs) -> Image.Image:
    """Seedream 纯文/图生图，用于三个设计区。

    refs 是 gr.File 返回值（可为空），自动转 PIL.Image 列表。
    """
    pil_refs = _gr_files_to_pil_list(refs)
    return meme_single.generate_single(role_img=None, prompt=prompt, extra_refs=pil_refs[:14])


def _save_generated_as_character(preview_img: Image.Image, name: str):
    """保存角色 + 刷新 meme_role 下拉。返回 (状态, dropdown_update)。"""
    if preview_img is None:
        return "请先生成角色定妆图再保存", gr.update()
    if not name or not name.strip():
        return "请填写角色名称", gr.update()
    try:
        path = meme.save_character(preview_img, name.strip())
    except Exception as e:
        return f"❌ 保存角色失败：{e}", gr.update()
    chars = meme.list_characters()
    update = gr.update(choices=chars, value=name.strip() if name.strip() in chars else None)
    return f"✅ 已保存角色：{path}。下拉已刷新。", update


def _save_preview_as_element(preview_img: Image.Image, name: str, description: str = "") -> str:
    """把设计区预览图保存进 elements 库。返回状态字符串。"""
    if preview_img is None:
        return "请先生成图片再保存"
    if not name or not name.strip():
        return "请填写元素名称"
    try:
        elem = elements.save_element(name.strip(), description=description.strip(), reference_img=preview_img)
    except Exception as e:
        return f"❌ 保存元素失败：{e}"
    return f"✅ 已保存进元素库：{elem['name']}（参考图={bool(elem.get('reference_filename'))}）"


def load_template_script(template_name):
    """从 meme_templates.json 加载分镜脚本 + 联动布局/字幕/风格。

    返回：分镜表 + 风格提示 + 布局 + 字幕样式（四元组，顺序对应 UI 更新）。
    """
    tpl = MEME_TEMPLATES.get(template_name, {})
    panels = tpl.get("panels", [])
    rows = [[p.get("角色", ""), p.get("场景", ""), p.get("台词", "")] for p in panels]
    if not rows:
        rows = [["", "", ""]]
    style = tpl.get("风格", "写实动漫风")
    grid = tpl.get("布局", "2x2")
    sub = tpl.get("字幕样式", "subtitle")
    return rows, style, grid, sub


def _collect_panel_roles(script_rows: list[list[str]]) -> list[str]:
    """从分镜表提取全部出现的角色名（去重，排除空值）。"""
    names: list[str] = []
    for row in script_rows:
        name = str(row[0]).strip() if row else ""
        if name and name not in names:
            names.append(name)
    return names


def generate_meme(
    role_name: str = "",
    scene_text: str = "",       # 场景提示词（文本描述）
    elements_text: str = "",    # 元素描述（每行一个，纯文本）
    style: str = "写实动漫风",
    extra: str = "",
    prompt_override: str = "",  # 整体生成的总提示词（优先级最高）
    scene_img: Image.Image | None = None,        # 从场景设计区「采用」的场景图
    elem_imgs: list[Image.Image] | None = None,  # 选中元素的参考图列表
):
    """单张梗图出图：角色定妆为 image 首位 + 场景图 + 选中元素图，合计 ≤14。

    prompt_override 存在则直接用；否则用 build_meme_prompt 兜底组装。
    """
    import io

    if not role_name or not role_name.strip():
        raise gr.Error("请先选择主角角色")
    if not meme.load_character_file_exists(role_name):
        raise gr.Error(f"角色「{role_name}」未注册：请先上传定妆图")

    role_img = meme.load_character(role_name)

    # 自动收集参考图：角色图（首位由 generate_single 处理）+ 场景 + 元素
    extra_list: list[Image.Image] = []
    seen: set[int] = set()

    def _add(img):
        if img is None:
            return
        if not isinstance(img, Image.Image):
            return
        key = id(img)
        if key in seen:
            return
        seen.add(key)
        extra_list.append(img)

    if scene_img is not None:
        _add(scene_img)
    for eimg in (elem_imgs or []):
        _add(eimg)

    # prompt
    prompt = prompt_override.strip() if prompt_override and prompt_override.strip() else (
        meme_single.build_meme_prompt(
            role=role_name, scene=scene_text, elements=elements_text,
            style=style, title="", extra=extra,
        )
    )

    gr.Info(f"正在生成梗图「{role_name}」，约 20-60 秒")
    try:
        img = meme_single.generate_single(role_img, prompt, extra_refs=extra_list[:13])
    except MemeError as e:
        gr.Warning(str(e))
        return None, f"❌ 生成失败：{e}"

    refs_cnt = 1 + len(extra_list)  # 角色 + 额外
    return img, f"✅ 已生成！主角={role_name}｜参考图 {refs_cnt} 张｜风格={style}"


# —— 合成区辅助：元素多选取图 + 整体生成总提示词 ——

def _collect_selected_elem_imgs(names: list[str]) -> list[Image.Image]:
    """多选元素名 → 逐个 load_element 取参考图 PIL 列表。"""
    from modules import elements as _elem
    imgs: list[Image.Image] = []
    for name in names or []:
        try:
            _, img = _elem.load_element(name)
            if img is not None:
                imgs.append(img)
        except Exception:
            pass
    return imgs


def _elem_multiselect_gallery(names: list[str]) -> list[Image.Image]:
    """用于 Gallery 组件：选中元素名 → 缩略图列表。"""
    return _collect_selected_elem_imgs(names)


def _build_multimodal_user_prompt(
    role_name: str, scene_text: str, elem_names: list[str],
    style: str, extra: str,
) -> tuple[str, list[dict]]:
    """收集各区域产出的参考图 + 标注文字 → (user_prompt_text, extra_user_content)。

    extra_user_content 每项 = {"type": "image_url", "image_url": {"url": data_URL}}
    """
    extra_content: list[dict] = []

    # 角色图
    role_img = None
    if role_name and meme.load_character_file_exists(role_name):
        try:
            role_img = meme.load_character(role_name)
        except Exception:
            role_img = None
    if role_img is not None:
        extra_content.append({
            "type": "image_url",
            "image_url": {"url": _pil_to_data_url(role_img)},
        })

    # 选中元素图
    elem_imgs = _collect_selected_elem_imgs(elem_names)
    for eimg in elem_imgs:
        extra_content.append({
            "type": "image_url",
            "image_url": {"url": _pil_to_data_url(eimg)},
        })

    # 注意：场景图来自 scene_state 但此处没有直接传入（在调用方传入）
    # scene_img 由调用方单独加

    # user_prompt 文字：逐图标注用途 + 整体要求
    lines = ["以下是本次创作的参考素材，请综合全部素材写一段有机统一的 Seedream 总提示词：\n"]
    if role_name:
        lines.append(f"🎯 角色：{role_name}（第一张图是角色定妆照，必须保持主角脸型/发型/衣着与定妆照一致）")
    if scene_text:
        lines.append(f"🏞️ 场景/背景要求：{scene_text}")
    if elem_names:
        lines.append(f"🎭 需要自然融入的梗元素：{', '.join(elem_names)}")
    if style:
        lines.append(f"🎨 画面风格：{style}")
    if extra:
        lines.append(f"📝 补充设定：{extra}")
    lines.append("""
要求：
- 以导演视角综合全部参考图与说明，输出一段 120-200 字的连贯 Seedream 中文 prompt
- 统一主体、构图、光影、风格、各元素如何自然融合，让画面看起来像一个整体
- 禁止分点罗列、禁止简单拼接参考图描述、禁止输出多个版本
- 只输出 prompt 正文，不要解释、不要 Markdown、不要 JSON""")

    return "\n".join(lines), extra_content


def _assemble_total_prompt(
    role_name: str,
    scene_text: str,
    elem_names: list[str],
    style: str,
    extra: str,
    scene_img: Image.Image | None,
) -> str:
    """整体生成总提示词：调方舟多模态 chat，收集全部参考图 + 标注。

    失败时回退到 build_meme_prompt 兜底，保证流程可用。
    """
    system_prompt = (
        "你是顶尖的 AI 梗图导演 + Seedream 提示词专家。"
        "你的任务不是把各段描述拼接起来，而是：以全部参考图为视觉依据、"
        "以文字标注为创作意图，综合出一段有机统一、画面连贯的 Seedream 中文总提示词。"
        "要求主角形象一致、场景自然、各梗元素不生硬堆砌、风格统一、构图饱满。"
    )

    user_text, extra_content = _build_multimodal_user_prompt(
        role_name, scene_text, elem_names, style, extra,
    )

    # 场景图单独加入（标注为第二张/后续图）
    if scene_img is not None:
        extra_content.append({
            "type": "image_url",
            "image_url": {"url": _pil_to_data_url(scene_img)},
        })

    result = ark_chat.call_ark_chat(
        system_prompt=system_prompt,
        user_prompt=user_text,
        extra_user_content=extra_content,
        timeout=45,
    )

    if result and result.strip():
        return result.strip()

    # 兜底：用 build_meme_prompt 规则组装
    gr.Warning("⚠️ AI 整体生成提示词失败，已回退规则拼接")
    return meme_single.build_meme_prompt(
        role=role_name or "",
        scene=scene_text or "",
        elements="\n".join(elem_names or []),
        style=style or "写实动漫风",
        title="",
        extra=extra or "",
    )


# —— 梗元素库操作 ——

def _refresh_element_dropdown():
    from modules import elements
    names = [e["name"] for e in elements.list_elements()]
    return gr.update(choices=names, value=names if names else [])


def _add_element_to_workspace(name: str, current: str) -> str:
    """从元素库选一个加入当前梗元素清单（不重复、不打断已有内容）。"""
    if not name:
        return current or ""
    existing = [l.strip() for l in (current or "").split("\n") if l.strip()]
    if name not in existing:
        existing.append(name)
    return "\n".join(existing)


def _save_current_as_element(name: str, elements_text: str) -> str:
    """把当前第一个梗元素保存进元素库。"""
    from modules import elements
    if not name or not name.strip():
        return "请填写元素名称"
    existing = [l.strip() for l in (elements_text or "").split("\n") if l.strip()]
    desc = existing[0] if existing else ""
    elem = elements.save_element(name.strip(), description=desc)
    return f"✅ 已保存元素「{name.strip()}」（含参考图={bool(elem.get('reference_filename'))}）"


def _assemble_full_prompt(role_name, scene, elements_text, style, title, extra) -> str:
    """把创作区各字段组装成完整 prompt（梗图工坊显式调用）。"""
    return meme_single.build_meme_prompt(
        role=role_name or "",
        scene=scene or "",
        elements=elements_text or "",
        style=style or "写实动漫风",
        title=title or "",
        extra=extra or "",
    )


# —— 热点方案「加入创作区」→ 分发到三个设计区（符合两步走）——

def _flatten_elements_for_design(elements: list) -> str:
    """把方案 list[dict] 梗元素格式化成「名称（含义）」每行一个，给 ed_prompt 用。"""
    lines: list[str] = []
    for e in elements or []:
        if isinstance(e, dict):
            name = e.get("name", "").strip()
            meaning = e.get("meaning", "").strip()
            if name:
                lines.append(f"{name}（{meaning}）" if meaning else name)
        elif isinstance(e, str) and e.strip():
            lines.append(e.strip())
    return "\n".join(lines)


def _scheme_join_workspace(scheme_id: str | None):
    """把热点方案素材分发到三个设计区（角色/场景/梗元素），合成区仅 style 预填。

    返回：8 个 gr.update + 1 条状态文案。
    顺序：rd_prompt, rd_extra, sd_prompt, ed_prompt, meme_style,
          meme_extra, meme_prompt_full, status
    """
    s = _get_scheme(scheme_id)
    if not s:
        gr.Warning("请先选择一个方案")
        return [gr.update()] * 7 + ["请先选择方案"]

    event = s.get("event", "")
    role_desc = s.get("role", "")
    scene_desc = s.get("scene", "")
    elems_text = _flatten_elements_for_design(s.get("elements", []))
    style = s.get("style", trending.DEFAULT_STYLE)

    return (
        # 角色设计区
        gr.update(value=role_desc),                        # rd_prompt
        gr.update(value=f"热榜事件背景：{event}"),          # rd_extra
        # 场景设计区
        gr.update(value=scene_desc),                        # sd_prompt
        # 梗元素设计区
        gr.update(value=elems_text),                       # ed_prompt
        # 合成区：风格预填，其他清空
        gr.update(value=style),                             # meme_style
        gr.update(value=""),                                # meme_extra
        gr.update(value=""),                                # meme_prompt_full
        # 状态
        (f"✅ 已分发到各设计区：「{event[:30]}」\n"
         f"→ 逐区点「AI 写提示词」→「生成」→「采用」，"
         f"再回合成区选角色+多选元素+「✨ 整体生成总提示词」出图"),
    )


def save_meme(img):
    """保存梗图成品到 outputs。"""
    if img is None:
        return "请先生成梗图再保存"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    path = OUTPUTS_DIR / f"meme_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"已保存：{path}"


# —— 今日热点推荐（辅助函数）——

def _scheme_display_text(s: dict) -> str:
    """把方案转成 dropdown 显示：[已生成] 事件名 | 来源。"""
    prefix = "✅ " if s.get("generated") else "⚪ "
    return f"{prefix}{s.get('event', '')[:30]} | {s.get('source', '')}"


def _refresh_scheme_dropdown(keep_id: str | None = None) -> gr.update:
    """读 DB 刷新 dropdown choices。keep_id 命中则保持选中，否则自动选第一条。"""
    schemes = trending.load_db()
    choices = []
    for s in schemes:
        choices.append((_scheme_display_text(s), s.get("id", "")))
    if keep_id and any(cid == keep_id for _, cid in choices):
        selected = keep_id
    else:
        selected = choices[0][1] if choices else None
    return gr.update(choices=choices, value=selected)


def _do_refresh_hotspots() -> tuple[str, Any, str]:
    """手动刷新：抓热榜 + 规则方案（不含 AI 深化）+ 落库 + 刷新下拉。

    Bug 5：手动刷新固定 ai_deepen=False，避免静默消耗 token。
    想让 AI 深化：点「✨ 仅 AI 深化选中方案」单独调。
    """
    try:
        stats = trending.fetch_and_update(ai_deepen=False)
    except Exception as e:
        gr.Warning(f"热点抓取异常：{e}")
        return f"❌ 热点抓取异常：{e}", gr.update(), "（无方案）"
    parts = [f"抓取 {stats['fetched']} 条"]
    if stats["new"]:
        parts.append(f"新增 {stats['new']}")
    if stats["updated"]:
        parts.append(f"更新 {stats['updated']}")
    parts.append(f"总计 {stats['total']} 条方案")
    if stats["sources_ok"]:
        parts.append(f"源：{' + '.join(stats['sources_ok'])}")
    if stats["sources_fail"]:
        parts.append(f"⚠️ 未覆盖：{' + '.join(stats['sources_fail'])}")
    status = "✅ " + "｜".join(parts)

    update = _refresh_scheme_dropdown()
    detail = "（从下拉列表选择方案查看详情）"
    schemes = trending.load_db()
    if schemes:
        detail = _format_scheme_detail(schemes[0])
    return status, update, detail


def _auto_refresh_tick() -> tuple[str, Any, str]:
    """Bug 5 修复：长间隔 Timer（每小时）触发，只在「今天未刷」时才真正抓。

    不触发出图、不触发 AI 深化（避免静默消耗 token），只抓热榜落库。
    返回 (状态, dropdown_update, detail_update) — 如果今天已刷过则保持现状不动。
    """
    if not trending.needs_daily_refresh():
        # 今天已刷过 → 保持当前下拉和详情不变，只返回状态说明
        return ("ℹ️ 今日已刷新过，跳过（下次跨天自动刷新）",
                gr.update(), gr.update())
    # 今天没刷过 → 静默抓一次，调用 fetch_and_update（ai_deepen=False）
    try:
        stats = trending.fetch_and_update(ai_deepen=False)
    except Exception as e:
        return (f"⚠️ 自动刷新异常：{e}", gr.update(), gr.update())

    parts = [f"🕐 后台自动刷新：抓取 {stats['fetched']} 条",
             f"新增 {stats['new']}", f"更新 {stats['updated']}", f"总计 {stats['total']}"]
    if stats["sources_ok"]:
        parts.append(f"源：{' + '.join(stats['sources_ok'])}")
    status = "✅ " + "｜".join(parts)
    return status, _refresh_scheme_dropdown(), _format_scheme_detail(trending.load_db()[0]) if trending.load_db() else gr.update()


def _deepen_selected(scheme_id: str | None) -> tuple[str, Any, str]:
    """只 AI 深化选中方案：调用 update_scheme 持久化（Bug 1 修复），刷新下拉但保持当前选中（Bug 2 修复）。"""
    s = _get_scheme(scheme_id)
    if not s:
        raise gr.Error("请先选择一个方案")
    try:
        from modules.trending import ai_deepen_one
        try:
            deep, method, brief = ai_deepen_one(
                title=s["event"],
                source=s.get("source", ""),
                cover_url=s.get("cover_url", "") or "",
                desc=(s.get("_desc") or ""),
            )
        except TypeError:
            # 旧签名兜底（理论上不会触发）
            deep, method = ai_deepen_one(s["event"], s.get("source", ""))
            brief = None
    except Exception as e:
        raise gr.Error(f"AI 深化失败：{e}")
    if method == "rule":
        merged = {**s, **deep}
        if brief:
            merged["research_brief"] = brief
            merged["research_confidence"] = brief.get("confidence")
        return ("⚠️ AI 深化失败，已回退规则兜底（检查 .env 中 ARK_API_KEY / ARK_EP_VISION 是否配置）",
                gr.update(), _format_scheme_detail(merged))

    from modules.meme_single import build_meme_prompt
    elems_flat = [e["name"] for e in deep.get("elements", [])]
    prompt = build_meme_prompt(
        role=deep["role"], scene=deep["scene"], elements="\n".join(elems_flat),
        style=deep["style"], title="",
        extra=f"热榜事件：{s['event']}｜梗点：{deep.get('meme_point')}｜情绪：{deep.get('mood')}｜构图：{deep.get('composition')}｜光线：{deep.get('lighting')}",
    )
    fields: dict = {
        "role": deep["role"], "scene": deep["scene"], "elements": deep["elements"],
        "style": deep["style"], "meme_point": deep.get("meme_point", ""),
        "mood": deep.get("mood", ""), "composition": deep.get("composition", ""),
        "lighting": deep.get("lighting", ""), "prompt": prompt, "deepened_by": "ai",
    }
    if brief:
        fields["research_brief"] = brief
        fields["research_confidence"] = brief.get("confidence")
    # Bug 1 修复：用 update_scheme 持久化，而不是先 load 再 _save_db 覆盖
    trending.update_scheme(scheme_id, fields)

    # 重新 load 拿最新数据确认持久化（Bug 1 验证）
    s_after = _get_scheme(scheme_id) or s
    # Bug 2 修复：keep_id=scheme_id 保持当前选中，不跳到第一条
    update = _refresh_scheme_dropdown(keep_id=scheme_id)
    conf_msg = f"，置信度={brief.get('confidence', '?')}" if brief else ""
    return (f"✅ AI 深化成功！{s['event'][:40]}  → 角色={deep['role'][:20]}  风格={deep['style']}{conf_msg}",
            update, _format_scheme_detail(s_after))


def _format_brief_text(brief: dict | None) -> str:
    """把 research_brief 格式化为可读文本用于 UI 展示。"""
    if not brief:
        return "（暂无调研档案，点击上方按钮可基于封面 + 简介 + 用户喂料生成）"
    lines = [
        f"📊 置信度：{brief.get('confidence', '?')}",
        f"🕐 调研时间：{brief.get('researched_at', '')}",
        f"📚 来源：{' ｜ '.join(brief.get('sources', [])[:6]) or '(无)'}",
        "",
        "📝 事件总结：",
        f"  {brief.get('summary', '(空)')}",
        "",
        "🎬 关键主体：",
    ]
    subs = brief.get("subjects", [])
    lines.append(f"  {'、'.join(subs) if subs else '(空)'}")
    lines += ["", "🎯 核心梗点："]
    mps = brief.get("meme_points", [])
    for mp in mps[:6]:
        lines.append(f"  • {mp}")
    if not mps:
        lines.append("  (空)")
    lines += ["", "🖼️ 视觉元素（来源标注：cover/user=事实，inference=推断）："]
    for ve in brief.get("visual_elements", [])[:10]:
        if isinstance(ve, dict):
            lines.append(f"  • {ve.get('name','')}  [来源:{ve.get('source','?')}]  — {ve.get('detail','')[:50]}")
        else:
            lines.append(f"  • {ve}")
    lines += ["", "👁️ 封面图事实："]
    for f in brief.get("facts_from_cover", [])[:5]:
        lines.append(f"  • {f}")
    if not brief.get("facts_from_cover"):
        lines.append("  (无封面或封面下载失败)")
    lines += ["", "🤔 模型推断："]
    infs = brief.get("inferences", [])
    if infs:
        for i in infs[:5]:
            lines.append(f"  • {i}")
    else:
        lines.append("  (无推断)")
    return "\n".join(lines)


def _research_selected(
    scheme_id: str | None,
    user_text: str = "",
    user_img=None,
) -> tuple[str, Any, Any, Any, str]:
    """调研选中方案。返回 (状态, 下拉update, 封面PIL, brief文本, 状态文本)。"""
    s = _get_scheme(scheme_id)
    if not s:
        return "⚠️ 请先选择一个方案", gr.update(), None, "（请先选择方案）", "未调研"

    try:
        from modules.trending import ai_deepen_one
        deep, method, brief = ai_deepen_one(
            title=s["event"],
            source=s.get("source", ""),
            cover_url=s.get("cover_url", "") or "",
            desc=(s.get("_desc") or ""),
            user_text=user_text or "",
            user_pil=user_img,
        )
    except TypeError:
        # 旧签名兜底
        try:
            from modules.trending import ai_deepen_one
            deep, method = ai_deepen_one(s["event"], s.get("source", ""))
            brief = None
        except Exception as e:
            return f"❌ 调研失败：{e}", gr.update(), None, "（调研出错）", "失败"
    except Exception as e:
        return f"❌ 调研失败：{e}", gr.update(), None, "（调研出错）", "失败"

    # 持久化 brief + 新方案
    try:
        from modules.meme_single import build_meme_prompt
        fields: dict = {
            "deepened_by": method,
        }
        if brief:
            fields["research_brief"] = brief
            fields["research_confidence"] = brief.get("confidence")
            if s.get("cover_url"):
                fields["cover_url"] = s["cover_url"]
        # 若也出了新方案（AI 成功），一并持久化
        if method == "ai":
            elems_flat = [e["name"] for e in deep.get("elements", [])]
            fields.update({
                "role": deep["role"], "scene": deep["scene"], "elements": deep["elements"],
                "style": deep["style"], "meme_point": deep.get("meme_point", ""),
                "mood": deep.get("mood", ""), "composition": deep.get("composition", ""),
                "lighting": deep.get("lighting", ""),
                "prompt": build_meme_prompt(
                    role=deep["role"], scene=deep["scene"], elements="\n".join(elems_flat),
                    style=deep["style"], title="",
                    extra=f"热榜事件：{s['event']}｜梗点：{deep.get('meme_point')}",
                ),
            })
        trending.update_scheme(scheme_id, fields)
    except Exception:
        pass  # 持久化失败不阻断 UI 展示

    # 尝试下载封面给预览
    cover_pil = None
    if s.get("cover_url"):
        try:
            from modules.event_research import download_cover
            cover_pil = download_cover(s["cover_url"])
        except Exception:
            cover_pil = None

    conf = (brief or {}).get("confidence", "low")
    src_count = len((brief or {}).get("sources", [])) if brief else 0
    status_msg = f"✅ 调研完成｜置信度={conf}｜{src_count} 个来源｜方案={method}"
    brief_text = _format_brief_text(brief)
    # keep 当前选中
    update = _refresh_scheme_dropdown(keep_id=scheme_id)
    return status_msg, update, cover_pil, brief_text, f"调研完成（{conf}）"


def _save_research_to_elements(scheme_id: str | None) -> str:
    """把当前方案的 research_brief.visual_elements 加入元素库。"""
    s = _get_scheme(scheme_id)
    if not s:
        return "⚠️ 请先选择一个方案"
    brief = s.get("research_brief")
    if not brief:
        return "⚠️ 当前方案暂无调研档案，请先点「🔍 调研并理解选中事件」"

    from modules import elements
    saved = 0
    skipped = 0
    for ve in brief.get("visual_elements", []):
        if not isinstance(ve, dict):
            continue
        name = str(ve.get("name", "")).strip()
        if not name:
            continue
        src = str(ve.get("source", ""))
        if src == "inference":  # 推断来源默认跳过（非事实）
            continue
        detail = str(ve.get("detail", "")).strip()
        try:
            elements.save_element(name, description=f"[事件调研-{src}] {detail}")
            saved += 1
        except Exception:
            skipped += 1

    if saved == 0:
        return f"⚠️ 无可用元素可入库（visual_elements 全是推断来源或为空，跳过 inference 共 {skipped} 条）"
    msg = f"✅ 已入库 {saved} 个梗元素"
    if skipped:
        msg += f"，跳过 {skipped} 条（inference 推断来源）"
    return msg


def _get_scheme(scheme_id: str | None) -> dict | None:
    if not scheme_id:
        return None
    for s in trending.load_db():
        if s.get("id") == scheme_id:
            return s
    return None


def _format_scheme_detail(s: dict) -> str:
    """Bug 3 修复：梗元素按「名称（含义）@位置」格式化，禁止 dict repr。"""
    status_tag = "✅ 已生成" if s.get("generated") else "⚪ 待生成"
    deep_tag = f"｜AI深化" if s.get("deepened_by") == "ai" else ""
    elem_str = trending.format_elements(s.get("elements", []))
    prompt = s.get("prompt", "")
    lines = [f"{status_tag}{deep_tag}  来源：{s.get('source', '')}  热榜关键词：{s.get('keyword', '')}"]
    if s.get("event"):
        lines.append(f"事件：{s.get('event', '')}")
    if s.get("role"):
        lines.append(f"主角：{s.get('role', '')}")
    if s.get("scene"):
        lines.append(f"场景：{s.get('scene', '')}")
    if s.get("style"):
        lines.append(f"风格：{s.get('style', '')}")
    lines.append(f"梗元素：\n{elem_str}")
    extras = []
    if s.get("meme_point"):
        extras.append(f"梗点：{s['meme_point']}")
    if s.get("mood"):
        extras.append(f"情绪：{s['mood']}")
    if s.get("composition"):
        extras.append(f"构图：{s['composition']}")
    if s.get("lighting"):
        extras.append(f"光线：{s['lighting']}")
    if extras:
        lines.append("补充：" + "｜".join(extras))
    lines.append(f"——— Prompt ———\n{prompt[:300]}{'…' if len(prompt) > 300 else ''}")
    return "\n".join(lines)


def _on_scheme_select(scheme_id: str | None) -> str:
    """下拉选中 → 显示详情。"""
    s = _get_scheme(scheme_id)
    if not s:
        return "（请先刷新热点或选择方案）"
    return _format_scheme_detail(s)


def _on_scheme_load(scheme_id: str | None):
    """一键加载 → 把方案字段填入编辑器。返回 7 个值：role, scene, elements, style, title, extra, status。"""
    s = _get_scheme(scheme_id)
    if not s:
        gr.Warning("请先选择一个方案")
        return [gr.update()] * 6 + ["请先刷新热点或选择方案"]
    # elements 现在是 list[dict]（name/meaning/position），需要提取 name 字段
    raw_elems = s.get("elements", [])
    elems_names = []
    for e in raw_elems:
        if isinstance(e, dict):
            n = e.get("name", "")
            if n:
                elems_names.append(n)
        elif isinstance(e, str):
            elems_names.append(e)
    elems_str = "\n".join(elems_names)
    return (
        gr.update(value=s.get("role", "")),
        gr.update(value=s.get("scene", "")),
        gr.update(value=elems_str),
        gr.update(value=s.get("style", "写实动漫风")),
        gr.update(value=""),  # title 留空
        gr.update(value=s.get("event", "")),  # 把事件原标题当 free extra
        f"✅ 已加载方案：{s.get('event', '')[:40]}  → 可在下方微调后点 🖼️ 生成梗图",
    )


def _on_scheme_generate(scheme_id: str | None):
    """一键生成：直接调 meme_single.make_meme（不经过编辑器）。角色预检：characters/ 里必须有对应角色。"""
    s = _get_scheme(scheme_id)
    if not s:
        raise gr.Error("请先选择一个创作方案")
    role = s.get("role", "").strip()
    if not role:
        raise gr.Error("该方案未指定主角角色，无法生成")
    if not meme.load_character_file_exists(role):
        raise gr.Error(
            f"缺少主角「{role}」的定妆图！\n"
            f"请先去「① 角色管理」上传角色（角色名必须是「{role}」），"
            f"或用「📋 一键加载」加载方案后手动改主角再生成"
        )
    try:
        gr.Info(f"正在生成梗图「{s.get('event', '')[:40]}」，约 20-60 秒")
        img = meme_single.make_meme(
            role_name=role,
            scene=s.get("scene", ""),
            elements="\n".join(s.get("elements", [])),
            style=s.get("style", "写实动漫风"),
            title="",
            extra=s.get("event", ""),
        )
    except MemeError as e:
        gr.Warning(str(e))
        return None, f"❌ 生成失败：{e}", f"方案「{s.get('event', '')[:30]}」生成失败"

    # 标记已生成
    trending.mark_generated(s.get("id", ""))

    return (
        img,
        f"✅ 方案「{s.get('event', '')[:40]}」已生成！风格={s.get('style', '')}",
        f"✅ 方案「{s.get('event', '')[:40]}」生成成功，数据库已标记 generated=true",
    )


# ============================================================
# UI 构建
# ============================================================

THEME = gr.themes.Soft(primary_hue="slate", secondary_hue="indigo").set(
    button_primary_background_fill="#4f46e5",
    button_primary_text_color="#ffffff",
    button_small_text_size="14px",
)

with gr.Blocks(title="Image Studio") as app:
    gr.Markdown("# Image Studio 图片风格化工作台")

    with gr.Tabs() as main_tabs:
        # —— Tab 1：智能调色 ——
        with gr.Tab("智能调色", id="color"):
            with gr.Row():
                with gr.Column():
                    in_img = gr.Image(type="pil", label="上传图片")
                    preset = gr.Dropdown(list(PRESETS), value="原片（不调整）", label="滤镜预设（一键套用）")
                    sliders = [
                        gr.Slider(-100, 100, 0, label="亮度"),
                        gr.Slider(-100, 100, 0, label="对比度"),
                        gr.Slider(-100, 100, 0, label="饱和度"),
                        gr.Slider(-100, 100, 0, label="色温（暖+ / 冷-）"),
                        gr.Slider(0, 100, 0, label="锐化"),
                        gr.Slider(0, 100, 0, label="暗角"),
                    ]
                    run_btn = gr.Button("开始处理", variant="primary")
                    ai_btn = gr.Button("🤖 一键 AI 自动调色", variant="secondary")
                    save_btn = gr.Button("保存到 outputs 文件夹")
                with gr.Column():
                    out_img = gr.Image(type="pil", label="处理结果")
                    ai_diagnosis = gr.Textbox(label="🩺 AI 诊断", lines=3, interactive=False,
                                             placeholder="点击「一键 AI 自动调色」后显示分析结果")
                    save_info = gr.Textbox(label="保存状态")

        # —— Tab 2：风格渲染 ——
        with gr.Tab("风格渲染", id="style"):
            # 先 ensure_lab()，确保内置风格已迁移、list_styles 可用
            style_lab.ensure_lab()

            style_list_init = style_lab.list_styles()
            # 用 indented_name 展示层级，但真实值仍用原始 name（Dropdown choices=[(显示名, 真实名)]）
            style_choices_init = [
                (style_lab.indented_name(s), s["name"]) for s in style_list_init
            ]
            style_default_init = style_list_init[0]["name"] if style_list_init else None

            with gr.Row():
                with gr.Column():
                    style_in_img = gr.Image(type="pil", label="上传图片")
                    style_dropdown = gr.Dropdown(
                        choices=style_choices_init,
                        value=style_default_init,
                        label="选择风格（内置 + 专属风格，缩进表示子风格）",
                    )
                    style_mode = gr.Radio(["轻量", "彻底"], value="轻量", label="重绘档位",
                                          info="轻量=保留原构图与细节，仅做风格化微调；彻底=大胆重绘，强化风格表现")
                    style_extra = gr.Textbox(label="补充描述（可选）", placeholder="例：让光线更暗一些，背景加些烟雾", lines=2)
                    style_gen_btn = gr.Button("🎨 开始生成", variant="primary")
                with gr.Column():
                    style_out_img = gr.Image(type="pil", label="风格化结果")
                    style_status = gr.Textbox(label="状态信息", interactive=False)
                    style_send_btn = gr.Button("↩️ 送回调色（载入智能调色标签页）")
                    style_save_btn = gr.Button("💾 保存到 outputs")
                    style_save_info = gr.Textbox(label="保存状态", interactive=False)

            # —— 我的风格创作（默认折叠）——
            with gr.Accordion("🎨 我的风格创作（上传参考图，AI 提炼成专属风格档案）", open=False):
                with gr.Row():
                    with gr.Column(scale=2):
                        new_style_name = gr.Textbox(label="风格名称", placeholder="例：我的赛博霓虹风")
                        new_style_desc = gr.Textbox(label="风格定位 / 想法", lines=2,
                                                    placeholder="一句话：想做什么风格？")
                        new_style_refs = gr.File(
                            label="参考图（1~N 张，多图紧凑缩略）",
                            file_count="multiple", file_types=["image"],
                        )
                        new_style_hint = gr.Textbox(label="补充说明（可选）", lines=2,
                                                     placeholder="例：希望偏冷色调、线条明显、未来感")
                    with gr.Column(scale=1):
                        new_style_ai_btn = gr.Button("✨ AI 提炼并保存风格", variant="primary")
                        new_style_manual_btn = gr.Button("📝 仅用文字创建风格", variant="secondary")
                        # 手动创建也需要 style_prompt 输入
                        new_style_manual_prompt = gr.Textbox(label="风格 prompt（80~150 字，可直接用于生图）",
                                                              lines=4, placeholder="例：...风格，...色调，...光影...")
                        new_style_status = gr.Textbox(label="状态", interactive=False)

                # —— 子风格延展（基于已有风格做系列）——
                with gr.Row():
                    with gr.Column(scale=2):
                        child_parent_dropdown = gr.Dropdown(
                            choices=[s["name"] for s in style_list_init],
                            value=style_default_init,
                            label="父风格（从全部风格选，含内置与自定义）",
                        )
                        child_name = gr.Textbox(label="子风格名称", placeholder="例：日系动漫·赛博霓虹")
                        child_variation = gr.Textbox(
                            label="差异化描述（必填：与父风格的不同）",
                            lines=3,
                            placeholder="例：霓虹紫红主色 + 金属机械材质 + 未来都市背景",
                        )
                        child_refs = gr.File(
                            label="参考图（可选，1~N 张）",
                            file_count="multiple", file_types=["image"],
                        )
                        child_hint = gr.Textbox(label="补充说明（可选）", lines=2)
                        child_gen_btn = gr.Button("🎨✨ 生成子风格（系列）", variant="primary")
                        child_status = gr.Textbox(label="状态", interactive=False)

            # —— 结果反哺与重新提炼（风格渲染结果区）——
            with gr.Accordion("🔁 结果反哺 & 风格养成", open=False):
                with gr.Row():
                    with gr.Column():
                        fb_target_dropdown = gr.Dropdown(
                            choices=[s["name"] for s in style_list_init],
                            value=style_default_init,
                            label="目标风格（把当前结果反哺给它）",
                        )
                    with gr.Column():
                        fb_feedback_btn = gr.Button("📥 把当前结果加入参考图", variant="secondary")
                        fb_refine_btn = gr.Button("🪄 基于参考图重新提炼风格档案", variant="secondary")
                    with gr.Column():
                        fb_status = gr.Textbox(label="反哺状态", interactive=False)

        # —— Tab 3：梗图工坊 ——
        with gr.Tab("梗图工坊", id="meme"):
            gr.Markdown(
                "💡 **两步走创作**：先在下方「角色/场景/梗元素」设计区（可 AI 辅助写提示词），"
                "再在「合成区」组装完整 prompt 出图。参考图越多，Seedream 4.0 还原越准。"
            )

            # —— 🔥 今日热点推荐（可折叠）——
            with gr.Accordion("🔥 今日热点推荐（可折叠）", open=False):
                with gr.Row():
                    refresh_btn = gr.Button("🔄 刷新热点（联网抓取）", variant="primary")
                    scheme_gen_btn = gr.Button("🖼️ 一键生成梗图（用方案直接出图）", variant="primary")
                    ai_deepen_btn = gr.Button("✨ 仅 AI 深化选中方案", variant="secondary")
                recommend_status = gr.Textbox(label="抓取状态", interactive=False)
                with gr.Row():
                    scheme_dropdown = gr.Dropdown([], value=None, label="选择创作方案", scale=2)
                    scheme_join_btn = gr.Button("📋 加入下方创作区", scale=1, variant="secondary")
                scheme_detail = gr.Textbox(label="方案详情", lines=4, interactive=False)

                # —— 🔍 事件调研 Accordion（v22 新增）——
                with gr.Accordion("🔍 事件调研（看懂热点再创作）", open=False):
                    gr.Markdown(
                        "💡 先把热点事件的真实内容、核心梗点、视觉元素搞清楚，"
                        "再基于事实做创作方案。支持 B 站封面自动理解 + 用户手动喂料。"
                    )
                    with gr.Row():
                        with gr.Column(scale=1):
                            research_user_text = gr.Textbox(
                                label="用户补充说明（可选，高优先级）",
                                lines=3,
                                placeholder="已知事件背景、关键信息、想强调的梗点等",
                            )
                            research_user_img = gr.Image(label="用户参考截图（可选）", type="pil")
                        with gr.Column(scale=1):
                            research_btn = gr.Button("🔍 调研并理解选中事件", variant="primary")
                            research_cover = gr.Image(label="封面预览（只读）", interactive=False, height=160)
                    research_brief_box = gr.Textbox(
                        label="调研档案（summary / 梗点 / 视觉元素 / 置信度 / 来源）",
                        lines=6, interactive=False,
                    )
                    with gr.Row():
                        research_save_btn = gr.Button("📥 把调研梗元素加入元素库", variant="secondary")
                        research_status = gr.Textbox(label="调研状态", interactive=False, scale=2)

            # —— 三个设计区 Tabs（角色 / 场景 / 梗元素，左右两栏范式一致）——
            DESIGN_IMG_H = 400  # 统一预览图高度（右栏主体）

            with gr.Tabs() as design_tabs:

                # ===== 角色设计区 =====
                with gr.Tab("① 角色设计", id="role_design"):
                    with gr.Row():
                        # 左栏：输入控制面板（scale=2，约 35%）
                        with gr.Column(scale=2):
                            rd_prompt = gr.Textbox(
                                label="生成提示词",
                                placeholder="例：卡通化的 BLG 上单 Bin，蓝色应援队服，攥紧拳头不服输",
                                lines=5,
                            )
                            rd_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                            rd_refs = gr.File(
                                label="参考图（多图紧凑缩略，仅作输入素材）",
                                file_count="multiple", file_types=["image"],
                                visible=True,  # gr.File 自带缩略图列表，限高由容器控制
                            )
                            rd_extra = gr.Textbox(
                                label="补充描述（可选）",
                                placeholder="例：表情凶狠，眼神锐利",
                                lines=2,
                            )
                            rd_save_name = gr.Textbox(
                                label="保存为角色时填写名称",
                                placeholder="例：BLG 上单 Bin",
                            )
                            rd_gen_btn = gr.Button("🖼️ 生成角色定妆图", variant="primary", size="lg")
                        # 右栏：结果区（scale=3，约 65%）
                        with gr.Column(scale=3):
                            rd_preview = gr.Image(
                                type="pil", label="预览（生成后显示）",
                                height=DESIGN_IMG_H, interactive=False,
                            )
                            with gr.Row():
                                rd_save_btn = gr.Button("💾 保存为角色", variant="primary")
                                rd_apply_btn = gr.Button("✅ 采用为当前主角", variant="secondary")
                            rd_status = gr.Textbox(label="状态", interactive=False)

                # ===== 场景设计区 =====
                with gr.Tab("② 场景设计", id="scene_design"):
                    with gr.Row():
                        with gr.Column(scale=2):
                            sd_prompt = gr.Textbox(
                                label="生成提示词",
                                placeholder="例：BLG 训练室，堆满外设和零食，墙上贴着战队海报，暖光",
                                lines=5,
                            )
                            sd_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                            sd_refs = gr.File(
                                label="参考图（多图紧凑缩略）",
                                file_count="multiple", file_types=["image"],
                            )
                            sd_extra = gr.Textbox(
                                label="补充描述（可选）",
                                placeholder="例：高饱和，整体氛围搞笑",
                                lines=2,
                            )
                            sd_save_name = gr.Textbox(
                                label="保存为背景素材时填写名称",
                                placeholder="例：BLG 训练室背景",
                            )
                            sd_gen_btn = gr.Button("🖼️ 生成背景场景图", variant="primary", size="lg")
                        with gr.Column(scale=3):
                            sd_preview = gr.Image(
                                type="pil", label="预览（生成后显示）",
                                height=DESIGN_IMG_H, interactive=False,
                            )
                            with gr.Row():
                                sd_save_btn = gr.Button("💾 保存进元素库", variant="primary")
                                sd_apply_btn = gr.Button("✅ 采用为当前场景", variant="secondary")
                            sd_status = gr.Textbox(label="状态", interactive=False)

                # ===== 梗元素设计区 =====
                with gr.Tab("③ 梗元素设计", id="elem_design"):
                    with gr.Row():
                        with gr.Column(scale=2):
                            ed_prompt = gr.Textbox(
                                label="生成提示词",
                                placeholder="例：大飞鼠玩偶，圆滚滚橘色，卡通风格",
                                lines=5,
                            )
                            ed_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                            ed_refs = gr.File(
                                label="参考图（多图紧凑缩略）",
                                file_count="multiple", file_types=["image"],
                            )
                            ed_extra = gr.Textbox(
                                label="补充描述（可选）",
                                placeholder="例：放在右上角作为彩蛋",
                                lines=2,
                            )
                            ed_save_name = gr.Textbox(
                                label="保存进元素库时填写名称",
                                placeholder="例：大飞鼠玩偶",
                            )
                            ed_gen_btn = gr.Button("🖼️ 生成梗元素图", variant="primary", size="lg")
                        with gr.Column(scale=3):
                            ed_preview = gr.Image(
                                type="pil", label="预览（生成后显示）",
                                height=DESIGN_IMG_H, interactive=False,
                            )
                            with gr.Row():
                                ed_save_btn = gr.Button("💾 保存进元素库", variant="primary")
                                ed_apply_btn = gr.Button("✅ 加入当前梗元素清单", variant="secondary")
                            ed_status = gr.Textbox(label="状态", interactive=False)

            # —— 合成区（分组卡片对齐）——
            # 跨组件 State：从场景设计区「采用」写入，合成区读取
            scene_state = gr.State(value={
                "img": None,        # PIL.Image | None
                "prompt": "",       # str
            })

            with gr.Accordion("🎨 合成区（从各设计区「采用」后整体生成总提示词）", open=True):
                # 行 1：主角 + 定妆 + 风格（等宽）
                with gr.Row():
                    meme_role = gr.Dropdown(
                        choices=meme.list_characters(),
                        value=meme.list_characters()[0] if meme.list_characters() else None,
                        label="主角角色（characters/）",
                        interactive=True, scale=2,
                    )
                    char_preview = gr.Image(
                        type="pil", label="定妆预览",
                        height=80, width=80, interactive=False, scale=1,
                    )
                    meme_style = gr.Dropdown(
                        choices=trending.get_available_styles(),
                        value=trending.DEFAULT_STYLE,
                        label="画面风格（presets/styles.json）",
                        interactive=True, scale=2,
                    )
                # 行 2：场景预览 + 元素多选（左右各半）
                with gr.Row():
                    with gr.Column(scale=1):
                        gr.Markdown("**🏞️ 场景（从设计区「采用」后显示）**")
                        scene_preview = gr.Image(
                            type="pil", label="场景预览",
                            height=180, interactive=False,
                        )
                        scene_prompt_display = gr.Textbox(
                            label="场景提示词", lines=2, interactive=False,
                            placeholder="从场景设计区点「✅ 采用为当前场景」后这里显示",
                        )
                    with gr.Column(scale=1):
                        gr.Markdown("**🎭 梗元素（多选 elements 库）**")
                        elem_multiselect = gr.Dropdown(
                            choices=[e["name"] for e in elements.list_elements()],
                            value=[], multiselect=True,
                            label="选择梗元素", interactive=True,
                        )
                        elem_gallery = gr.Gallery(
                            label="元素缩略图",
                            columns=4, height=150, interactive=False,
                            object_fit="contain",
                        )
                # 行 3：补充设定
                meme_extra = gr.Textbox(
                    label="补充设定（可选，整行）",
                    placeholder="例：主角表情愤怒，整体高饱和，画面右上角藏彩蛋",
                    lines=2,
                )
                # 行 4：整体生成 + 总提示词
                with gr.Row():
                    total_prompt_gen_btn = gr.Button(
                        "✨ 整体生成总提示词（多图多模态）",
                        variant="primary", scale=1,
                    )
                    meme_prompt_full = gr.Textbox(
                        label="总提示词（AI 整体生成后可编辑，最终以此为准）",
                        lines=5, scale=4,
                    )

            # —— 成品区 ——

            # —— 成品区 ——
            with gr.Accordion("🖼️ 成品区", open=True):
                meme_gen_btn = gr.Button("🖼️ 生成梗图", variant="primary", size="lg")
                with gr.Row():
                    meme_out = gr.Image(type="pil", label="梗图成品（只读）", height=450, interactive=False, scale=2)
                    meme_status = gr.Textbox(label="状态", interactive=False, scale=1)
                with gr.Row():
                    meme_save_btn = gr.Button("💾 保存到 outputs")
                    meme_send_btn = gr.Button("↩️ 送回调色（载入智能调色）")
                meme_save_info = gr.Textbox(label="保存状态", interactive=False)

    # ============================================================
    # 事件绑定
    # ============================================================

    # —— 智能调色 ——
    inputs = [in_img] + sliders
    run_btn.click(process_image, inputs, out_img)
    in_img.change(process_image, inputs, out_img)
    for s in sliders:
        s.change(process_image, inputs, out_img)
    preset.change(apply_preset, [preset, in_img], sliders + [out_img])
    save_btn.click(save_image, out_img, save_info)
    ai_btn.click(ai_auto_tune, in_img, sliders + [out_img, ai_diagnosis])
    in_img.change(reset_on_clear, in_img, ai_diagnosis)

    # —— 风格渲染 ——
    style_gen_btn.click(stylize_image, inputs=[style_in_img, style_dropdown, style_mode, style_extra],
                        outputs=[style_out_img, style_status])
    style_send_btn.click(send_to_color, style_out_img, outputs=[in_img, main_tabs])
    style_save_btn.click(save_stylize, [style_out_img, style_dropdown], style_save_info)

    # —— 我的风格创作（新增自定义风格 → 下拉自动刷新 + 选上）——
    def _refresh_style_dropdown(keep_name: str | None = None) -> gr.update:
        names = style_lab.list_styles()
        choices = [(style_lab.indented_name(s), s["name"]) for s in names]
        value = keep_name if keep_name and any(s["name"] == keep_name for s in names) else (names[0]["name"] if names else None)
        return gr.update(choices=choices, value=value)

    def _do_new_style_ai(name, desc, refs, hint):
        if not name or not name.strip():
            gr.Warning("请填写风格名称")
            return gr.update(), "⚠️ 请先填写风格名称"
        pil_list = _gr_files_to_pil_list(refs)
        if not pil_list:
            gr.Warning("请至少上传一张参考图（或改用「仅用文字创建风格」）")
            return gr.update(), "⚠️ 请上传参考图"
        gr.Info("✨ AI 正在看图提炼风格（方舟多模态视觉模型）...")
        try:
            profile = style_lab.extract_style_from_images(
                name=name.strip(),
                description=desc.strip(),
                pil_images=pil_list,
                user_hint=hint.strip(),
            )
        except style_lab.StyleLabError as e:
            gr.Warning(str(e))
            return gr.update(), f"❌ AI 提炼风格失败：{e}"
        dropdown_update = _refresh_style_dropdown(profile["name"])
        return dropdown_update, (
            f"✅ 已保存风格「{profile['name']}」（source={profile['source']}）\n"
            f"prompt 长度={len(profile.get('style_prompt', ''))}｜参考图 {len(profile.get('reference_filenames', []))} 张\n"
            f"已自动在上方下拉选中它，可直接试渲染。"
        )

    def _do_new_style_manual(name, desc, manual_prompt):
        if not name or not name.strip():
            gr.Warning("请填写风格名称")
            return gr.update(), "⚠️ 请先填写风格名称"
        if not manual_prompt or not manual_prompt.strip():
            gr.Warning("请填写风格 prompt")
            return gr.update(), "⚠️ 请填写风格 prompt（80~150 字，可直接用于生图）"
        try:
            profile = style_lab.create_style_manual(
                name=name.strip(),
                description=desc.strip(),
                style_prompt=manual_prompt.strip(),
            )
        except style_lab.StyleLabError as e:
            gr.Warning(str(e))
            return gr.update(), f"❌ 创建失败：{e}"
        dropdown_update = _refresh_style_dropdown(profile["name"])
        return dropdown_update, (
            f"✅ 已保存风格「{profile['name']}」（source=manual）\n"
            f"prompt 长度={len(manual_prompt.strip())}｜已自动在上方下拉选中。"
        )

    new_style_ai_btn.click(
        _do_new_style_ai,
        inputs=[new_style_name, new_style_desc, new_style_refs, new_style_hint],
        outputs=[style_dropdown, new_style_status],
        concurrency_limit=1,
    )
    new_style_manual_btn.click(
        _do_new_style_manual,
        inputs=[new_style_name, new_style_desc, new_style_manual_prompt],
        outputs=[style_dropdown, new_style_status],
    )

    # —— 子风格延展 ——
    def _do_child_style(parent_name, child_n, variation_desc, refs, hint):
        if not parent_name:
            gr.Warning("请选父风格")
            return gr.update(), "⚠️ 请先选择父风格"
        if not child_n or not child_n.strip():
            gr.Warning("请填子风格名称")
            return gr.update(), "⚠️ 请填写子风格名称"
        if not variation_desc or not variation_desc.strip():
            gr.Warning("请填差异化描述")
            return gr.update(), "⚠️ 请填写差异化描述（与父风格的不同）"
        gr.Info("🎨✨ 正在生成子风格（方舟多模态，保留父风格共性基因 + 差异化）...")
        pil_list = _gr_files_to_pil_list(refs)
        try:
            profile, fallback = style_lab.extend_child_style(
                parent_name=parent_name.strip(),
                child_name=child_n.strip(),
                variation_desc=variation_desc.strip(),
                pil_images=pil_list or None,
                user_hint=(hint or "").strip(),
            )
        except style_lab.StyleLabError as e:
            gr.Warning(str(e))
            return gr.update(), f"❌ 创建子风格失败：{e}"
        fb_tag = "（⚠️ 规则兜底生成，可后续重新提炼）" if fallback else ""
        msg = (
            f"✅ 已创建子风格「{profile['name']}」{fb_tag}\n"
            f"parent={parent_name}｜lineage={' → '.join(profile['lineage'])}\n"
            f"source={profile['source']}｜prompt 长度={len(profile.get('style_prompt', ''))}"
        )
        dropdown_update = _refresh_style_dropdown(profile["name"])
        # 同步刷新父风格下拉与反哺目标下拉
        try:
            new_names = [s["name"] for s in style_lab.list_styles()]
            child_parent_dropdown_update = gr.update(choices=new_names, value=parent_name.strip())
            fb_target_dropdown_update = gr.update(choices=new_names, value=profile["name"])
        except Exception:
            child_parent_dropdown_update = gr.update()
            fb_target_dropdown_update = gr.update()
        return dropdown_update, child_parent_dropdown_update, fb_target_dropdown_update, msg

    child_gen_btn.click(
        _do_child_style,
        inputs=[child_parent_dropdown, child_name, child_variation, child_refs, child_hint],
        outputs=[style_dropdown, child_parent_dropdown, fb_target_dropdown, child_status],
        concurrency_limit=1,
    )

    # —— 结果反哺 & 重新提炼 ——
    def _do_feedback(target_name, result_img):
        if not target_name:
            return "⚠️ 请选目标风格"
        if result_img is None:
            return "⚠️ 先生成风格化结果再反哺"
        try:
            p = style_lab.feedback_image(target_name.strip(), result_img)
        except style_lab.StyleLabError as e:
            gr.Warning(str(e))
            return f"❌ 反哺失败：{e}"
        ref_count = len(p.get("reference_filenames", []))
        return f"✅ 已把当前结果加入「{p['name']}」参考图（共 {ref_count} 张）"

    fb_feedback_btn.click(
        _do_feedback,
        inputs=[fb_target_dropdown, style_out_img],
        outputs=fb_status,
    )

    def _do_refine(target_name):
        if not target_name:
            return gr.update(), "⚠️ 请选目标风格"
        gr.Info("🪄 正在基于参考图重新提炼风格档案（方舟多模态）...")
        try:
            p = style_lab.refine_from_references(target_name.strip())
        except style_lab.StyleLabError as e:
            gr.Warning(str(e))
            return gr.update(), f"❌ 重新提炼失败：{e}"
        return gr.update(), (
            f"✅ 已刷新「{p['name']}」档案｜source={p['source']}｜"
            f"prompt 长度={len(p.get('style_prompt', ''))}｜version={p.get('version')}"
        )

    fb_refine_btn.click(
        _do_refine,
        inputs=[fb_target_dropdown],
        outputs=[fb_status],
        concurrency_limit=1,
    )

    # —— 梗图工坊：三个设计区（角色 / 场景 / 梗元素）——

    # 1. 角色设计区
    rd_ai_prompt.click(
        lambda refs, prompt, extra: (gr.Info("🤖 正在让方舟写角色提示词...") or _role_ai_prompt(refs, prompt, extra)),
        inputs=[rd_refs, rd_prompt, rd_extra],
        outputs=rd_prompt,
    )

    def _do_role_gen(prompt, refs):
        if not prompt.strip():
            return None, "⚠️ 请先填 prompt（或点「AI 写提示词」）"
        gr.Info("🖼️ Seedream 正在出角色定妆图，约 15-45 秒...")
        try:
            img = _design_gen(prompt, refs)
            return img, "✅ 角色定妆图已生成"
        except MemeError as e:
            return None, f"❌ 生成失败：{e}"

    rd_gen_btn.click(
        _do_role_gen,
        inputs=[rd_prompt, rd_refs],
        outputs=[rd_preview, rd_status],
        concurrency_limit=1,
    )
    rd_save_btn.click(
        _save_generated_as_character,
        inputs=[rd_preview, rd_save_name],
        outputs=[rd_status, meme_role],
    )
    rd_apply_btn.click(
        lambda img, name: (
            (gr.update(value=name.strip()), f"✅ 采用「{name.strip()}」为当前主角")
            if (name and name.strip() and img is not None)
            else (gr.update(), "⚠️ 先保存角色再采用")
        ),
        inputs=[rd_preview, rd_save_name],
        outputs=[meme_role, rd_status],
    )

    # 2. 场景设计区
    sd_ai_prompt.click(
        lambda refs, prompt, extra: (gr.Info("🤖 正在让方舟写场景提示词...") or _scene_ai_prompt(refs, prompt, extra)),
        inputs=[sd_refs, sd_prompt, sd_extra],
        outputs=sd_prompt,
    )

    def _do_scene_gen(prompt, refs):
        if not prompt.strip():
            return None, "⚠️ 请先填 prompt（或点「AI 写提示词」）"
        gr.Info("🖼️ Seedream 正在出场景背景图，约 15-45 秒...")
        try:
            img = _design_gen(prompt, refs)
            return img, "✅ 场景背景图已生成"
        except MemeError as e:
            return None, f"❌ 生成失败：{e}"

    sd_gen_btn.click(
        _do_scene_gen,
        inputs=[sd_prompt, sd_refs],
        outputs=[sd_preview, sd_status],
        concurrency_limit=1,
    )
    sd_save_btn.click(
        lambda img, name, desc: _save_preview_as_element(img, name, description=desc),
        inputs=[sd_preview, sd_save_name, sd_prompt],
        outputs=sd_status,
    )

    # 3. 梗元素设计区
    ed_ai_prompt.click(
        lambda refs, prompt, extra: (gr.Info("🤖 正在让方舟写梗元素提示词...") or _elem_ai_prompt(refs, prompt, extra)),
        inputs=[ed_refs, ed_prompt, ed_extra],
        outputs=ed_prompt,
    )

    def _do_elem_gen(prompt, refs):
        if not prompt.strip():
            return None, "⚠️ 请先填 prompt（或点「AI 写提示词」）"
        gr.Info("🖼️ Seedream 正在出梗元素图，约 15-45 秒...")
        try:
            img = _design_gen(prompt, refs)
            return img, "✅ 梗元素图已生成"
        except MemeError as e:
            return None, f"❌ 生成失败：{e}"

    ed_gen_btn.click(
        _do_elem_gen,
        inputs=[ed_prompt, ed_refs],
        outputs=[ed_preview, ed_status],
        concurrency_limit=1,
    )
    ed_save_btn.click(
        _save_preview_as_element,
        inputs=[ed_preview, ed_save_name, ed_prompt],
        outputs=ed_status,
    )
    ed_apply_btn.click(
        lambda name: f"✅ 记住元素「{name.strip()}」← 到合成区多选下拉选择" if (name and name.strip()) else "⚠️ 先填元素名",
        inputs=[ed_save_name],
        outputs=ed_status,
    )

    # —— 梗图工坊：合成区 ——
    # 角色下拉 change → 定妆预览
    meme_role.change(
        lambda n: meme.load_character(n) if n else None,
        meme_role, char_preview,
    )
    # 元素多选 change → 缩略图 Gallery + 刷新 choices
    elem_multiselect.change(
        lambda names: _elem_multiselect_gallery(names),
        elem_multiselect, elem_gallery,
    )

    def _apply_scene_to_state(preview_img, scene_prompt, current_state):
        """场景设计区「采用为当前场景」→ 写入 State + 合成区预览回填。"""
        if preview_img is None and not scene_prompt.strip():
            return gr.update(), gr.update(), {"img": None, "prompt": ""}, "⚠️ 先生成或填 prompt"
        new_state = {"img": preview_img, "prompt": scene_prompt or current_state.get("prompt", "")}
        return (
            gr.update(value=scene_prompt or ""),       # scene_prompt_display
            gr.update(value=preview_img),              # scene_preview
            new_state,                                  # scene_state
            f"✅ 场景已采用进合成区：{scene_prompt[:30]}..." if scene_prompt else "⚠️ 只有图没有提示词",
        )

    sd_apply_btn.click(
        _apply_scene_to_state,
        inputs=[sd_preview, sd_prompt, scene_state],
        outputs=[scene_prompt_display, scene_preview, scene_state, sd_status],
    )

    def _do_total_prompt_gen(role_name, scene_display_text, elem_names, style, extra, scene_state_val):
        """整体生成总提示词（多图多模态方舟 chat）。"""
        if not role_name or not role_name.strip():
            raise gr.Error("请先选择主角角色")
        if not elem_names:
            gr.Warning("⚠️ 还没选梗元素（可选，但建议选）")

        scene_prompt_from_state = (scene_state_val or {}).get("prompt", "")
        scene_text = scene_display_text or scene_prompt_from_state or ""
        scene_img = (scene_state_val or {}).get("img")

        gr.Info("✨ AI 正在整体生成总提示词（多图多模态）...")
        try:
            total = _assemble_total_prompt(
                role_name=role_name,
                scene_text=scene_text,
                elem_names=elem_names or [],
                style=style or "写实动漫风",
                extra=extra or "",
                scene_img=scene_img,
            )
        except Exception as e:
            gr.Warning(f"⚠️ AI 整体生成失败：{e}，已回退规则拼接")
            total = meme_single.build_meme_prompt(
                role=role_name or "", scene=scene_text,
                elements="\n".join(elem_names or []),
                style=style or "写实动漫风", title="", extra=extra or "",
            )
        return total

    total_prompt_gen_btn.click(
        _do_total_prompt_gen,
        inputs=[meme_role, scene_prompt_display, elem_multiselect, meme_style, meme_extra, scene_state],
        outputs=meme_prompt_full,
    )

    # —— 梗图工坊：今日热点推荐 ——
    refresh_btn.click(_do_refresh_hotspots,
                      outputs=[recommend_status, scheme_dropdown, scheme_detail])
    scheme_dropdown.change(_on_scheme_select, scheme_dropdown, scheme_detail)
    scheme_join_btn.click(
        _scheme_join_workspace, scheme_dropdown,
        outputs=[rd_prompt, rd_extra, sd_prompt, ed_prompt, meme_style,
                 meme_extra, meme_prompt_full, recommend_status],
    )
    scheme_gen_btn.click(_on_scheme_generate, scheme_dropdown,
                         outputs=[meme_out, meme_status, recommend_status],
                         concurrency_limit=1)
    ai_deepen_btn.click(_deepen_selected, scheme_dropdown,
                        outputs=[recommend_status, scheme_dropdown, scheme_detail])

    # —— 🔍 事件调研（v22 新增）——
    research_btn.click(
        _research_selected,
        inputs=[scheme_dropdown, research_user_text, research_user_img],
        outputs=[recommend_status, scheme_dropdown, research_cover, research_brief_box, research_status],
    )
    research_save_btn.click(
        _save_research_to_elements,
        inputs=[scheme_dropdown],
        outputs=[research_status],
    )
    # 下拉切换时若该方案已有 brief，自动展示
    def _on_scheme_select_with_brief(scheme_id):
        s = _get_scheme(scheme_id)
        detail = _format_scheme_detail(s) if s else gr.update()
        brief_text = _format_brief_text((s or {}).get("research_brief"))
        cover_pil = None
        if s and s.get("cover_url"):
            try:
                from modules.event_research import download_cover
                cover_pil = download_cover(s["cover_url"])
            except Exception:
                pass
        return detail, brief_text, cover_pil
    scheme_dropdown.change(
        _on_scheme_select_with_brief, scheme_dropdown,
        outputs=[scheme_detail, research_brief_box, research_cover],
    )

    auto_timer = gr.Timer(value=3600, active=True)
    auto_timer.tick(_auto_refresh_tick,
                    outputs=[recommend_status, scheme_dropdown, scheme_detail])

    # —— 梗图工坊：成品区（自动收集 refs）——
    def _do_final_gen(role_name, scene_disp, elem_names, style, extra, total_prompt, scene_state_val):
        scene_img = (scene_state_val or {}).get("img")
        scene_text = scene_disp or (scene_state_val or {}).get("prompt", "")
        elem_imgs = _collect_selected_elem_imgs(elem_names or [])

        return generate_meme(
            role_name=role_name,
            scene_text=scene_text,
            elements_text="\n".join(elem_names or []),
            style=style,
            extra=extra,
            prompt_override=total_prompt,
            scene_img=scene_img,
            elem_imgs=elem_imgs,
        )

    meme_gen_btn.click(
        _do_final_gen,
        inputs=[meme_role, scene_prompt_display, elem_multiselect, meme_style, meme_extra,
                meme_prompt_full, scene_state],
        outputs=[meme_out, meme_status],
        concurrency_limit=1,
    )
    meme_save_btn.click(save_meme, meme_out, meme_save_info)
    meme_send_btn.click(send_to_color, meme_out, outputs=[in_img, main_tabs])


if __name__ == "__main__":
    app.launch(inbrowser=True, show_error=True, theme=THEME)
