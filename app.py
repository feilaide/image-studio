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

# 合成区风格下拉里的「自定义风格」特殊项
CUSTOM_STYLE_OPTION = "✏️ 自定义风格…"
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


_ROLE_SYSTEM = (
    "你是游戏与短剧的角色定妆提示词专家，为 Seedream 4.0 编写中文画面提示词。"
    "只输出一段连贯的提示词正文，不要解释、不要 Markdown、不要分点编号、不要 JSON，字数 180-280 字。"
    "严格按以下层次逐项描写，缺项也要合理补全："
    "1.面容：脸型、五官（眼睛形状与颜色、眉、鼻、唇）、肤色、妆容、表情神态；"
    "2.发型与头饰：发色、发长、卷曲或编发、发饰、帽子、兽耳等种族特征；"
    "3.身材与姿态：体型、站姿或动作、镜头景别与视角（全身定妆）；"
    "4.服装：上装、下装或裙装、版型、层次、面料材质，明确主色与辅色；"
    "5.配饰：首饰、徽章、腰带、挂件等，控制数量、有疏密节奏；"
    "6.手持道具：武器或物品的造型与材质；"
    "7.光线与背景：统一光源、简洁背景、整体画风。"
    "若给了参考图，必须逐项对照参考图如实描写，参考图里没有的装饰、颜色、道具一律不得新增，保证身份与造型一致。"
    "审美硬约束：统一色调，明确一个主色、一到两个辅色，高饱和色只做小面积点缀；"
    "装饰做减法、不平均堆砌标志；光效克制，禁止满屏自发光、发光粒子与彩带堆砌；"
    "禁止彩虹色、塑料感、网红脸、过度磨皮、角色融合、多余肢体、呆板立正、其他游戏画风、文字水印。"
)

_SCENE_SYSTEM = (
    "你是游戏与短剧的场景背景提示词专家，为 Seedream 4.0 编写中文画面提示词。"
    "只输出一段连贯的提示词正文，不要解释、不要 Markdown、不要分点编号、不要 JSON，字数 150-240 字。"
    "严格按以下层次逐项描写："
    "1.环境空间与整体布局；2.主体建筑或主要物件；3.材质纹理与质感；"
    "4.色调：明确一个主色、一到两个辅色，高饱和色只做小面积点缀；"
    "5.光线、时间与天气；6.氛围、景深与镜头视角；7.整体画风。"
    "若给了参考图，必须对照参考图如实描写，参考图里没有的元素一律不得新增。"
    "审美硬约束：统一色调、光效克制，禁止满屏自发光、发光粒子与彩带堆砌、彩虹色、"
    "高饱和大色块平铺、脏乱背景、文字水印。"
)

_ELEM_SYSTEM = (
    "你是游戏与短剧的梗元素提示词专家，为 Seedream 4.0 编写中文画面提示词。"
    "只输出一段连贯的提示词正文，不要解释、不要 Markdown、不要分点编号、不要 JSON，字数 120-200 字。"
    "严格按以下层次逐项描写："
    "1.物件或形象的主体造型；2.材质质感；3.配色：一个主色、一到两个辅色，高饱和只做点缀；"
    "4.若是拟人形象则描写五官与表情；5.细节装饰，控制数量、不堆砌；"
    "6.背景保持纯白或极简洁；7.镜头景别与视角。"
    "若给了参考图，必须对照参考图如实描写，参考图里没有的元素一律不得新增。"
    "审美硬约束：统一色调、装饰做减法，禁止满屏自发光、发光粒子、彩虹色、塑料感、"
    "角色融合、多余肢体、文字水印。"
)

_DESIGN_SYSTEMS = {"role": _ROLE_SYSTEM, "scene": _SCENE_SYSTEM, "elem": _ELEM_SYSTEM}

_REVISE_SYSTEM = (
    "你在修改一份已有的画面提示词。请根据用户的修改意见，在原提示词基础上做最小必要调整："
    "只改动用户明确要求的部分，其余内容、描写顺序与整体风格保持不变，"
    "不要新增用户没要求的元素。只输出修改后的完整提示词正文，不要解释、不要 Markdown。"
)


def _design_ai_prompt(kind: str, refs, idea: str, extra: str) -> str:
    """统一方舟 chat 写提示词。kind 取值：'role'/'scene'/'elem'。

    idea 是用户的一句话想法（来自独立输入框），与终版提示词分离。
    带参考图时走多模态（extra_user_content 含 image_url）；没参考图时纯文本。
    """
    system_prompt = _DESIGN_SYSTEMS.get(kind, _ELEM_SYSTEM)
    user_prompt = ""
    if idea and idea.strip():
        user_prompt += f"用户的想法：{idea.strip()}\n"
    if extra and extra.strip():
        user_prompt += f"补充描述：{extra.strip()}\n"
    if not user_prompt.strip():
        user_prompt = "没给文字方向，请根据参考图逐项写一段高质量提示词。"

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
        # 失败兜底：保留用户想法与补充，不返回空
        return (idea or "") + (f"｜{extra}" if extra else "")
    return result.strip()


def _design_revise(kind: str, current_prompt: str, suggestion: str) -> str:
    """按用户自然语言建议，在终版提示词基础上修改；任何异常都回退原提示词。"""
    if not current_prompt or not current_prompt.strip():
        return current_prompt or ""
    if not suggestion or not suggestion.strip():
        return current_prompt
    try:
        result = ark_chat.call_ark_chat(
            system_prompt=_REVISE_SYSTEM,
            user_prompt=(
                f"原提示词：{current_prompt.strip()}\n"
                f"修改意见：{suggestion.strip()}"
            ),
        )
    except Exception:
        return current_prompt
    if not result or not result.strip():
        return current_prompt  # 安全回退，不丢原稿
    return result.strip()


def _role_ai_prompt(refs, idea, extra):
    return _design_ai_prompt("role", refs, idea, extra)


def _scene_ai_prompt(refs, idea, extra):
    return _design_ai_prompt("scene", refs, idea, extra)


def _elem_ai_prompt(refs, idea, extra):
    return _design_ai_prompt("elem", refs, idea, extra)


def _design_gen(prompt: str, refs, size: str = "2K") -> Image.Image:
    """Seedream 纯文/图生图，用于三个设计区；按所选比例传 size。"""
    pil_refs = _gr_files_to_pil_list(refs)
    return meme_single.generate_single(
        role_img=None, prompt=prompt, extra_refs=pil_refs[:14], size=size
    )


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


def save_meme(img):
    """保存梗图成品到 outputs。"""
    if img is None:
        return "请先生成梗图再保存"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    path = OUTPUTS_DIR / f"meme_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"已保存：{path}"



def _silent_fetch() -> None:
    """启动时静默抓一次热榜（每日一次）。失败不报错、不弹窗、不写任何 UI。"""
    try:
        if trending.needs_daily_refresh():
            trending.fetch_and_update(ai_deepen=False)
    except Exception:
        pass


def _do_custom_style_visible(style):
    """风格下拉：选中自定义项 → 显示小框并清空旧画风；选固定风格 → 隐藏并清空。"""
    if style == CUSTOM_STYLE_OPTION:
        return gr.update(visible=True), ""
    return gr.update(visible=False), ""


def _do_custom_style_apply(brief):
    """自定义画风：一句话描述 → 扩写为 style_prompt 写入 override State。"""
    if not brief or not brief.strip():
        return "", "⚠️ 请先写一句画风描述"
    gr.Info("✨ AI 正在扩写画风...")
    try:
        result = style_lab.expand_style_from_text(brief.strip())
    except style_lab.StyleLabError as e:
        gr.Warning(str(e))
        return "", f"❌ {e}"
    return result["style_prompt"], f"✅ 已采用自定义画风（{len(result['style_prompt'])} 字）"


# ============================================================
# v29：预览 → 对话迭代 → 定稿（模块级，便于离线测试）
# ============================================================

def _collect_refs(role_name, scene_state_val, elem_names) -> list[Image.Image]:
    """参考图顺序：角色定妆图首位 → 场景 → 梗元素（截断时优先保留角色）。"""
    refs: list[Image.Image] = []
    try:
        if role_name:
            role_img = meme.load_character(role_name)
            if role_img is not None:
                refs.append(role_img)
    except Exception:
        pass
    scene_img = (scene_state_val or {}).get("img")
    if scene_img is not None:
        refs.append(scene_img)
    refs.extend(_collect_selected_elem_imgs(elem_names or []))
    return refs


def _do_preview(role_name, scene_st, elem_names, total_prompt, provider, ws):
    """生成第 1 轮预览。"""
    ws = dict(ws or {})
    prompt = str(total_prompt or "").strip()
    if not prompt:
        gr.Warning("请先点「✨ 整体生成总提示词」")
        return gr.update(), "⚠️ 还没有总提示词", ws, gr.update(), gr.update()
    gr.Info("🖼️ 正在生成预览...")
    try:
        from modules.image_providers import generate_image
        refs = _collect_refs(role_name, scene_st, elem_names)
        img = generate_image(provider, prompt, refs, size="2K")
    except Exception as e:
        gr.Warning(f"预览生成失败：{e}")
        return gr.update(), f"❌ {e}", ws, gr.update(), gr.update()

    ws.update({"prompt": prompt, "round": 1, "finalized": False, "has_preview": True})
    return (
        img,
        "✅ 预览中（第 1 轮）——可继续用一句话提修改意见",
        ws,
        gr.update(interactive=True),
        gr.update(interactive=True),
    )


def _do_revise(revise_kind, feedback, current_img, role_name, scene_st, elem_names, provider, ws):
    """按意见迭代：改画面=重绘；改字幕=本地加字（不出图、不改 prompt）。"""
    ws = dict(ws or {})
    if not ws.get("has_preview") or current_img is None:
        gr.Warning("请先生成预览")
        return gr.update(), "⚠️ 请先生成预览", ws
    fb = str(feedback or "").strip()
    if not fb:
        gr.Warning("请填写修改意见")
        return gr.update(), "⚠️ 请填写修改意见", ws

    rnd = int(ws.get("round", 1)) + 1

    if revise_kind == "改字幕":
        try:
            from modules.caption import draw_caption
            img = draw_caption(current_img, fb, style="subtitle")
        except Exception as e:
            return gr.update(), f"❌ 加字幕失败：{e}", ws
        ws["round"] = rnd
        return img, f"✅ 已加字幕（第 {rnd} 轮）", ws

    gr.Info("🎨 正在按意见重绘...")
    try:
        from modules.blueprint import revise_prompt
        from modules.image_providers import generate_image
        new_prompt = revise_prompt(ws.get("prompt", ""), fb)
        refs = _collect_refs(role_name, scene_st, elem_names)
        img = generate_image(provider, new_prompt, refs, size="2K")
    except Exception as e:
        return gr.update(), f"❌ 修改失败：{e}", ws

    ws["prompt"] = new_prompt
    ws["round"] = rnd
    return img, f"✅ 已按意见重绘（第 {rnd} 轮）", ws


def _do_finalize(current_img, ws):
    """定稿：把预览冻结为成品，锁定迭代控件。"""
    ws = dict(ws or {})
    if current_img is None or not ws.get("has_preview"):
        gr.Warning("请先生成预览再定稿")
        return (
            gr.update(visible=False), "⚠️ 请先生成预览", ws,
            gr.update(), gr.update(), gr.update(), gr.update(visible=False),
            gr.update(), gr.update(),
        )
    ws["finalized"] = True
    return (
        gr.update(value=current_img, visible=True),
        "✅ 已定稿，可保存或送回调色",
        ws,
        gr.update(interactive=False),
        gr.update(interactive=False),
        gr.update(interactive=False),
        gr.update(visible=True),
        gr.update(interactive=True),
        gr.update(interactive=True),
    )


def _do_reopen(ws):
    """退回继续修改：解锁迭代控件、隐藏成品图。"""
    ws = dict(ws or {})
    ws["finalized"] = False
    return (
        ws,
        gr.update(interactive=True),
        gr.update(interactive=True),
        gr.update(interactive=True),
        gr.update(visible=False),
        gr.update(visible=False),
        gr.update(interactive=False),
        gr.update(interactive=False),
    )


# ============================================================
# UI 构建
# ============================================================
# v25 UI 产品化重构：全局 Sidebar + 三主 Tab + 创作工坊四步骤
# 后端 modules 零改动；控件 Python 变量名全部保留，事件绑定区不变
# ============================================================

# —— 视觉设计变量（改色只改变量值，不改结构）——
CUSTOM_CSS = """
:root{
  --is-primary:#5b8def;
  --is-accent:#ff8fb3;
  --is-ink:#1f2544;
  --is-muted:#9aa0b5;
  --is-bg:#f4f6fb;
  --is-card:#ffffff;
  --is-line:#eceef4;
  --is-radius:14px;
  --is-shadow:0 8px 24px rgba(31,37,68,.08);
}
.gradio-container{background:var(--is-bg)!important;max-width:100%!important}
/* Sidebar 深色渐变 */
.sidebar{background:linear-gradient(180deg,#1f2544,#2d3561)!important;border-right:1px solid rgba(255,255,255,.06)!important}
.sidebar .label-wrap,.sidebar label{color:#cfd4f0!important}
.sidebar .gr-button{background:rgba(255,255,255,.06)!important;border-radius:8px!important;color:#e8ebff!important;border:1px solid rgba(255,255,255,.08)!important}
.sidebar .gr-button:hover{background:rgba(255,255,255,.14)!important}
/* 卡片化容器 */
.gr-accordion,.gr-box{border-radius:var(--is-radius)!important;background:var(--is-card)!important;border:1px solid var(--is-line)!important;box-shadow:var(--is-shadow)!important}
/* 按钮主色 */
.gr-button-primary{background:var(--is-primary)!important;border-radius:var(--is-radius)!important;color:#fff!important;border:none!important}
.gr-button-primary:hover{filter:brightness(1.08)!important}
/* Tab 选中高亮 */
.tabs-bar > .selected{color:var(--is-primary)!important;border-bottom:2px solid var(--is-primary)!important}
/* 标题 */
h1,h2,h3,h4{color:var(--is-ink)!important}
/* 输入框 */
.gr-input,.gr-textbox textarea{border-radius:10px!important;border:1px solid var(--is-line)!important}
"""

THEME = gr.themes.Soft(primary_hue="slate", secondary_hue="indigo").set(
    button_primary_background_fill="#4f46e5",
    button_primary_text_color="#ffffff",
    button_small_text_size="14px",
)

with gr.Blocks(title="Image Studio") as app:

    # ============================================================
    # 全局布局：左 Sidebar + 右主区域
    # ============================================================
    with gr.Row():
        with gr.Sidebar(width=260, open=True, position="left"):
            # 品牌占位（Logo 待设计，虚线框）
            gr.Markdown(
                """
                <div style="
                    padding:12px; text-align:center;
                    border:1px dashed rgba(255,255,255,.25);
                    border-radius:12px; margin-bottom:18px;
                    color:#cfd4f0;
                ">
                <div style="font-size:22px; font-weight:700; letter-spacing:.5px;">📐 Image Studio</div>
                <div style="font-size:12px; opacity:.6; margin-top:4px;">Logo 占位 · 待设计</div>
                </div>
                """.strip()
            )

            # 资产分组
            gr.Markdown("**资产**", elem_classes=["sidebar-section-title"])
            nav_style_btn = gr.Button("🎨 风格库", elem_classes=["sidebar-nav"])
            nav_elem_btn = gr.Button("🎭 元素角色库", elem_classes=["sidebar-nav"])

            # 底部状态（只读）
            gr.Markdown("---")
            gr.Markdown(
                """
                <div style="font-size:12px; color:#9aa0b5; line-height:1.7;">
                当前模型：Seedream 4.0<br/>
                风格数：<span id="nav-style-count">-</span><br/>
                元素数：<span id="nav-elem-count">-</span>
                </div>
                """.strip()
            )

        # —— 主区域：三主导航 Tab ——
        with gr.Column(scale=8):
            with gr.Tabs(elem_id="main_tabs") as main_tabs:

                # ============================================================
                # Tab 1：智能调色（原样平移）
                # ============================================================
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

                # ============================================================
                # Tab 2：风格渲染（原样平移）
                # ============================================================
                with gr.Tab("风格渲染", id="style"):
                    style_lab.ensure_lab()
                    style_list_init = style_lab.list_styles()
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

                    # —— 我的风格创作 ——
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
                                new_style_manual_prompt = gr.Textbox(label="风格 prompt（80~150 字）",
                                                                      lines=4, placeholder="例：...风格，...色调，...光影...")
                                new_style_status = gr.Textbox(label="状态", interactive=False)

                        # 子风格延展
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

                    # —— 结果反哺与养成 ——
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

                # ============================================================
                # Tab 3：创作工坊（原「梗图工坊」重构为四步骤）
                # ============================================================
                with gr.Tab("创作工坊", id="studio"):
                    with gr.Tabs(elem_id="studio_steps") as studio_steps:

                        # —— ① 准备（起点：选已有主角 或 上传主角图 → 进入设计）——
                        with gr.Tab("① 准备", id="step_prepare"):
                            gr.Markdown(
                                "### 🚀 开始创作\n"
                                "选一个已有主角，或上传一张主角图保存为新角色，然后进入设计。"
                            )
                            with gr.Row():
                                with gr.Column(scale=1):
                                    meme_role = gr.Dropdown(
                                        choices=meme.list_characters(),
                                        value=meme.list_characters()[0] if meme.list_characters() else None,
                                        label="选择已有主角",
                                        interactive=True,
                                    )
                                    char_preview = gr.Image(
                                        type="pil", label="定妆预览",
                                        height=200, interactive=False,
                                    )
                                with gr.Column(scale=1):
                                    gr.Markdown("**没有合适的主角？上传一张定妆图，保存为新角色**")
                                    prepare_role_img = gr.Image(type="pil", label="上传主角图")
                                    prepare_role_name = gr.Textbox(
                                        label="角色名称", placeholder="例：BLG 上单 Bin",
                                    )
                                    prepare_role_save_btn = gr.Button("💾 保存为主角", variant="secondary")
                                    prepare_status = gr.Textbox(label="状态", interactive=False)
                            prepare_indie_btn = gr.Button("▶️ 进入设计 →", variant="primary", size="lg")

                        # —— ② 设计（角色 / 场景 / 梗元素，原样平移）——
                        with gr.Tab("② 设计", id="step_design"):
                            DESIGN_IMG_H = 400
                            # 比例下拉：(显示名, 实际像素)；像素均在 Seedream 允许范围
                            ROLE_RATIOS = [
                                ("竖版 3:4（推荐）", "1536x2048"),
                                ("竖版 2:3", "1440x2160"),
                                ("方图 1:1", "2048x2048"),
                            ]
                            SCENE_RATIOS = [
                                ("横版 16:9（推荐）", "2048x1152"),
                                ("横版 3:2", "2048x1360"),
                                ("方图 1:1", "2048x2048"),
                            ]
                            ELEM_RATIOS = [
                                ("方图 1:1（推荐）", "2048x2048"),
                                ("竖版 2:3", "1440x2160"),
                            ]
                            with gr.Tabs() as design_tabs:
                                # ===== 角色设计区 =====
                                with gr.Tab("① 角色设计", id="role_design"):
                                    with gr.Row():
                                        with gr.Column(scale=2):
                                            rd_refs = gr.File(
                                                label="参考图（多图紧凑缩略，仅作输入素材）",
                                                file_count="multiple", file_types=["image"],
                                            )
                                            rd_idea = gr.Textbox(
                                                label="一句话想法（可选）",
                                                placeholder="例：蓝粉渐变卷发的灵娃娃格温，温柔浅笑，冠军裙装",
                                                lines=2,
                                            )
                                            rd_extra = gr.Textbox(
                                                label="补充描述（可选）",
                                                placeholder="例：表情更温柔，配色克制一些",
                                                lines=2,
                                            )
                                            rd_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                                            rd_prompt = gr.Textbox(
                                                label="终版提示词（可手动编辑）",
                                                lines=8,
                                                interactive=True,
                                            )
                                            with gr.Row():
                                                rd_revise = gr.Textbox(
                                                    label="修改提示词（填一句修改建议）",
                                                    placeholder="例：裙子改成深蓝色，去掉多余挂件",
                                                    lines=1, scale=3,
                                                )
                                                rd_revise_btn = gr.Button("应用修改", variant="secondary", scale=1)
                                            rd_ratio = gr.Dropdown(
                                                choices=ROLE_RATIOS, value="1536x2048", label="画面比例"
                                            )
                                            rd_gen_btn = gr.Button("🖼️ 生成角色定妆图", variant="primary", size="lg")
                                            rd_save_name = gr.Textbox(
                                                label="保存为角色时填写名称",
                                                placeholder="例：蓝粉格温",
                                            )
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
                                            sd_refs = gr.File(
                                                label="参考图（多图紧凑缩略）",
                                                file_count="multiple", file_types=["image"],
                                            )
                                            sd_idea = gr.Textbox(
                                                label="一句话想法（可选）",
                                                placeholder="例：BLG 训练室，堆满外设和零食，暖光",
                                                lines=2,
                                            )
                                            sd_extra = gr.Textbox(
                                                label="补充描述（可选）",
                                                placeholder="例：高饱和，整体氛围搞笑",
                                                lines=2,
                                            )
                                            sd_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                                            sd_prompt = gr.Textbox(
                                                label="终版提示词（可手动编辑）",
                                                lines=8,
                                                interactive=True,
                                            )
                                            with gr.Row():
                                                sd_revise = gr.Textbox(
                                                    label="修改提示词（填一句修改建议）",
                                                    placeholder="例：把墙面换成深色，减少杂物",
                                                    lines=1, scale=3,
                                                )
                                                sd_revise_btn = gr.Button("应用修改", variant="secondary", scale=1)
                                            sd_ratio = gr.Dropdown(
                                                choices=SCENE_RATIOS, value="2048x1152", label="画面比例"
                                            )
                                            sd_gen_btn = gr.Button("🖼️ 生成背景场景图", variant="primary", size="lg")
                                            sd_save_name = gr.Textbox(
                                                label="保存为背景素材时填写名称",
                                                placeholder="例：BLG 训练室背景",
                                            )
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
                                            ed_refs = gr.File(
                                                label="参考图（多图紧凑缩略）",
                                                file_count="multiple", file_types=["image"],
                                            )
                                            ed_idea = gr.Textbox(
                                                label="一句话想法（可选）",
                                                placeholder="例：大飞鼠玩偶，圆滚滚橘色，卡通风格",
                                                lines=2,
                                            )
                                            ed_extra = gr.Textbox(
                                                label="补充描述（可选）",
                                                placeholder="例：放在右上角作为彩蛋",
                                                lines=2,
                                            )
                                            ed_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                                            ed_prompt = gr.Textbox(
                                                label="终版提示词（可手动编辑）",
                                                lines=8,
                                                interactive=True,
                                            )
                                            with gr.Row():
                                                ed_revise = gr.Textbox(
                                                    label="修改提示词（填一句修改建议）",
                                                    placeholder="例：换成奶白色，耳朵小一点",
                                                    lines=1, scale=3,
                                                )
                                                ed_revise_btn = gr.Button("应用修改", variant="secondary", scale=1)
                                            ed_ratio = gr.Dropdown(
                                                choices=ELEM_RATIOS, value="2048x2048", label="画面比例"
                                            )
                                            ed_gen_btn = gr.Button("🖼️ 生成梗元素图", variant="primary", size="lg")
                                            ed_save_name = gr.Textbox(
                                                label="保存进元素库时填写名称",
                                                placeholder="例：大飞鼠玩偶",
                                            )
                                        with gr.Column(scale=3):
                                            ed_preview = gr.Image(
                                                type="pil", label="预览（生成后显示）",
                                                height=DESIGN_IMG_H, interactive=False,
                                            )
                                            with gr.Row():
                                                ed_save_btn = gr.Button("💾 保存进元素库", variant="primary")
                                                ed_apply_btn = gr.Button("✅ 加入当前梗元素清单", variant="secondary")
                                            ed_status = gr.Textbox(label="状态", interactive=False)

                        # —— ③ 合成（原样平移 + 蓝图 Accordion）——
                        with gr.Tab("③ 合成", id="step_compose"):
                            scene_state = gr.State(value={
                                "img": None,
                                "prompt": "",
                            })

                            with gr.Group():
                                gr.Markdown("### 🎨 合成区（从各设计区「采用」后整体生成总提示词）")
                                with gr.Row():
                                    meme_style = gr.Dropdown(
                                        choices=trending.get_available_styles() + [CUSTOM_STYLE_OPTION],
                                        value=trending.DEFAULT_STYLE,
                                        label="画面风格（选「✏️ 自定义风格…」可现写现用）",
                                        interactive=True, scale=2,
                                    )
                                with gr.Group(visible=False) as custom_box:
                                    custom_brief = gr.Textbox(
                                        label="一句话描述你的画风", lines=2,
                                        placeholder="例：冷冷的高级赛博风，蓝紫霓虹，金属质感",
                                    )
                                    with gr.Row():
                                        custom_apply_btn = gr.Button("✨ 生成并采用", variant="secondary", scale=1)
                                        custom_status = gr.Textbox(label="状态", interactive=False, scale=3)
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
                                meme_extra = gr.Textbox(
                                    label="补充设定（可选，整行）",
                                    placeholder="例：主角表情愤怒，整体高饱和，画面右上角藏彩蛋",
                                    lines=2,
                                )
                                provider_dd = gr.Dropdown(
                                    choices=["qwen", "seedream"],
                                    value="qwen",
                                    label="出图模型（与上方「画面风格」是两回事）",
                                    interactive=True,
                                )
                                gr.Markdown(
                                    "💡 qwen 最多带 3 张参考图；需要更多参考可切 seedream（最多 14 张）。",
                                    elem_classes=["hint"],
                                )

                                with gr.Row():
                                    total_prompt_gen_btn = gr.Button(
                                        "✨ 整体生成总提示词（多图多模态）",
                                        variant="primary", scale=1,
                                    )
                                    gr.Markdown(
                                        "💡 点一次即可：后端自动完成「结构化 + 强约束 + 润色」，"
                                        "生成可直接出图的提示词。",
                                        scale=2,
                                    )

                                # 总提示词默认隐藏，需要时在高级区展开查看/微调
                                with gr.Accordion("高级·查看/编辑提示词", open=False):
                                    meme_prompt_full = gr.Textbox(
                                        label="总提示词（AI 生成后可微调，最终以此为准）",
                                        lines=5,
                                    )

                                expanded_style_state = gr.State("")

                        # —— ④ 成品（预览 → 对话迭代 → 定稿）——
                        with gr.Tab("④ 成品", id="step_final"):
                            with gr.Group():
                                gr.Markdown(
                                    "### 🖼️ 预览与迭代\n"
                                    "先生成预览，再用一句话提修改意见；满意后点「定稿为成品」再保存。"
                                )
                                preview_state = gr.State({
                                    "prompt": "", "round": 0, "finalized": False, "has_preview": False,
                                })
                                preview_btn = gr.Button("🖼️ 生成预览", variant="primary", size="lg")
                                preview_image = gr.Image(
                                    type="pil", label="定稿前预览（可反复修改）",
                                    height=450, interactive=False,
                                )
                                revise_type = gr.Radio(
                                    ["改画面", "改字幕"], value="改画面", label="修改方式",
                                )
                                revise_text = gr.Textbox(
                                    label="用一句话描述要改什么", lines=2,
                                    placeholder="改画面：把小橘猫移到左下角｜改字幕：底部加一行「BLG 加油」",
                                )
                                with gr.Row():
                                    revise_btn = gr.Button("提交修改", variant="primary")
                                    finalize_btn = gr.Button("✅ 定稿为成品", variant="secondary")
                                reopen_btn = gr.Button("↩️ 退回继续修改", visible=False)
                                round_text = gr.Textbox(label="状态", interactive=False)

                                final_image = gr.Image(
                                    type="pil", label="成品（定稿后可保存）",
                                    height=450, interactive=False, visible=False,
                                )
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
        lambda refs, idea, extra: (gr.Info("🤖 正在写角色提示词...") or _role_ai_prompt(refs, idea, extra)),
        inputs=[rd_refs, rd_idea, rd_extra],
        outputs=rd_prompt,
    )
    rd_revise_btn.click(
        lambda prompt, suggestion: _design_revise("role", prompt, suggestion),
        inputs=[rd_prompt, rd_revise],
        outputs=rd_prompt,
    )

    def _do_role_gen(prompt, refs, ratio):
        if not prompt or not prompt.strip():
            return None, "⚠️ 请先填想法并点「AI 写提示词」"
        gr.Info("🖼️ Seedream 正在出角色定妆图，约 15-45 秒...")
        try:
            img = _design_gen(prompt, refs, ratio)
            return img, "✅ 角色定妆图已生成"
        except MemeError as e:
            return None, f"❌ 生成失败：{e}"

    rd_gen_btn.click(
        _do_role_gen,
        inputs=[rd_prompt, rd_refs, rd_ratio],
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
        lambda refs, idea, extra: (gr.Info("🤖 正在写场景提示词...") or _scene_ai_prompt(refs, idea, extra)),
        inputs=[sd_refs, sd_idea, sd_extra],
        outputs=sd_prompt,
    )
    sd_revise_btn.click(
        lambda prompt, suggestion: _design_revise("scene", prompt, suggestion),
        inputs=[sd_prompt, sd_revise],
        outputs=sd_prompt,
    )

    def _do_scene_gen(prompt, refs, ratio):
        if not prompt or not prompt.strip():
            return None, "⚠️ 请先填想法并点「AI 写提示词」"
        gr.Info("🖼️ Seedream 正在出场景背景图，约 15-45 秒...")
        try:
            img = _design_gen(prompt, refs, ratio)
            return img, "✅ 场景背景图已生成"
        except MemeError as e:
            return None, f"❌ 生成失败：{e}"

    sd_gen_btn.click(
        _do_scene_gen,
        inputs=[sd_prompt, sd_refs, sd_ratio],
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
        lambda refs, idea, extra: (gr.Info("🤖 正在写梗元素提示词...") or _elem_ai_prompt(refs, idea, extra)),
        inputs=[ed_refs, ed_idea, ed_extra],
        outputs=ed_prompt,
    )
    ed_revise_btn.click(
        lambda prompt, suggestion: _design_revise("elem", prompt, suggestion),
        inputs=[ed_prompt, ed_revise],
        outputs=ed_prompt,
    )

    def _do_elem_gen(prompt, refs, ratio):
        if not prompt or not prompt.strip():
            return None, "⚠️ 请先填想法并点「AI 写提示词」"
        gr.Info("🖼️ Seedream 正在出梗元素图，约 15-45 秒...")
        try:
            img = _design_gen(prompt, refs, ratio)
            return img, "✅ 梗元素图已生成"
        except MemeError as e:
            return None, f"❌ 生成失败：{e}"

    ed_gen_btn.click(
        _do_elem_gen,
        inputs=[ed_prompt, ed_refs, ed_ratio],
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

    def _do_total_prompt_gen(role_name, scene_display_text, elem_names, style, extra, scene_state_val, style_override=""):
        """整体生成总提示词（多图多模态方舟 chat）。"""
        if not role_name or not role_name.strip():
            raise gr.Error("请先选择主角角色")
        if not elem_names:
            gr.Warning("⚠️ 还没选梗元素（可选，但建议选）")
        # 风格智能扩写结果优先（「✅ 用于本次合成」写入）
        style = (style_override or "").strip() or style

        scene_prompt_from_state = (scene_state_val or {}).get("prompt", "")
        scene_text = scene_display_text or scene_prompt_from_state or ""
        scene_img = (scene_state_val or {}).get("img")

        gr.Info("✨ AI 正在整体生成总提示词（自动蓝图增强）...")
        try:
            # 统一管线：自然语言意图 → 结构化蓝图 → 强约束骨架 → 润色
            from modules.blueprint import compose_final_prompt
            total = compose_final_prompt(
                role_name=role_name,
                scene_text=scene_text,
                elem_names=elem_names or [],
                style=style or "写实动漫风",
                extra=extra or "",
            )
            if not total or not str(total).strip():
                raise RuntimeError("管线返回空提示词")
        except Exception as e:
            gr.Warning(f"⚠️ 蓝图增强管线不可用（{e}），改用多模态整体生成")
            try:
                total = _assemble_total_prompt(
                    role_name=role_name,
                    scene_text=scene_text,
                    elem_names=elem_names or [],
                    style=style or "写实动漫风",
                    extra=extra or "",
                    scene_img=scene_img,
                )
            except Exception as e2:
                gr.Warning(f"⚠️ AI 整体生成失败：{e2}，已回退规则拼接")
                total = meme_single.build_meme_prompt(
                    role=role_name or "", scene=scene_text,
                    elements="\n".join(elem_names or []),
                    style=style or "写实动漫风", title="", extra=extra or "",
                )
        return total

    total_prompt_gen_btn.click(
        _do_total_prompt_gen,
        inputs=[meme_role, scene_prompt_display, elem_multiselect, meme_style, meme_extra,
                scene_state, expanded_style_state],
        outputs=meme_prompt_full,
    )

    # —— 热点完全后端化：启动时静默抓一次（每日一次，无 UI、失败静默）——
    app.load(_silent_fetch)


    # ============================================================
    # v29：预览 → 对话迭代 → 定稿
    # ============================================================
    preview_btn.click(
        _do_preview,
        inputs=[meme_role, scene_state, elem_multiselect, meme_prompt_full, provider_dd, preview_state],
        outputs=[preview_image, round_text, preview_state, revise_btn, finalize_btn],
        concurrency_limit=1,
    )
    revise_btn.click(
        _do_revise,
        inputs=[revise_type, revise_text, preview_image, meme_role, scene_state,
                elem_multiselect, provider_dd, preview_state],
        outputs=[preview_image, round_text, preview_state],
        concurrency_limit=1,
    )
    finalize_btn.click(
        _do_finalize,
        inputs=[preview_image, preview_state],
        outputs=[final_image, round_text, preview_state, preview_btn, revise_btn,
                 finalize_btn, reopen_btn, meme_save_btn, meme_send_btn],
        concurrency_limit=1,
    )
    reopen_btn.click(
        _do_reopen,
        inputs=[preview_state],
        outputs=[preview_state, preview_btn, revise_btn, finalize_btn, reopen_btn,
                 final_image, meme_save_btn, meme_send_btn],
    )
    meme_save_btn.click(save_meme, final_image, meme_save_info)
    meme_send_btn.click(send_to_color, final_image, outputs=[in_img, main_tabs])

    # ============================================================
    # v26：准备步骤 + 风格智能扩写事件
    # ============================================================

    def _do_prepare_indie():
        """进入设计步骤。"""
        return gr.update(selected="step_design")

    prepare_indie_btn.click(_do_prepare_indie, outputs=[studio_steps])
    prepare_role_save_btn.click(
        upload_character,
        inputs=[prepare_role_img, prepare_role_name],
        outputs=[prepare_status, meme_role],
    )

    # —— Sidebar 快捷导航 ——
    nav_style_btn.click(lambda: gr.update(selected="style"), outputs=[main_tabs])
    nav_elem_btn.click(lambda: gr.update(selected="step_design"), outputs=[studio_steps])

    # —— ✏️ 自定义风格（收进风格下拉，轻量小框）——
    meme_style.change(_do_custom_style_visible, meme_style, [custom_box, expanded_style_state])
    custom_apply_btn.click(_do_custom_style_apply, custom_brief, [expanded_style_state, custom_status])


if __name__ == "__main__":
    app.launch(inbrowser=True, show_error=True, theme=THEME, css=CUSTOM_CSS)
