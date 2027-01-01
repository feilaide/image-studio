"""Image Studio 主程序：本地浏览器界面，启动后自动打开网页。"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import gradio as gr
from PIL import Image

from modules import ark_client, ark_chat, stylize, meme, meme_single, caption, trending, elements, style_lab
from modules import avatar as avatar_mod
from modules.avatar import DEFAULT_AVATAR_REL, resolve_avatar_path
from modules.ark_client import ArkVisionError
from modules.color_adjust import adjust
from modules.meme import MemeError
from modules.stylize import StylizeError
from agent.ui import build_agent_tab, AGENT_CSS
from agent.ui import default_mock, mode_label, toggle_mode
from agent.ui import _memory_bootstrap as ui_memory_bootstrap

BASE_DIR = Path(__file__).parent
OUTPUTS_DIR = BASE_DIR / "outputs"
PRESETS = json.loads((BASE_DIR / "presets" / "filters.json").read_text(encoding="utf-8"))
MEME_TEMPLATES = json.loads((BASE_DIR / "presets" / "meme_templates.json").read_text(encoding="utf-8"))

# 合成区风格下拉里的「自定义风格」特殊项
CUSTOM_STYLE_OPTION = "✏️ 自定义风格…"
KEYS = ["brightness", "contrast", "saturation", "temperature", "sharpness", "vignette"]

# 元素库排序模式：name（默认）/ recent
_ELEM_SORT_MODE = "name"
# 元素来源筛选：all（默认）/ with_source / no_source
_ELEM_SOURCE_FILTER = "all"

# 作品库：只收这些后缀，排除 `_` 前缀测试文件
WORKS_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
WORKS_LIMIT = 60

# 风格渲染示例素材：缺失的文件自动跳过
STYLE_SAMPLE_DIR = BASE_DIR / "assets" / "samples"
STYLE_SAMPLES = [
    ("人像", STYLE_SAMPLE_DIR / "style_sample_portrait.jpg"),
    ("柯基", STYLE_SAMPLE_DIR / "style_sample_corgi.jpg"),
    ("湖景", STYLE_SAMPLE_DIR / "style_sample_lake.jpg"),
]
STYLE_SAMPLE_FILES = [str(path) for _, path in STYLE_SAMPLES if path.is_file()]


def _collect_works(root: Path, limit: int = WORKS_LIMIT):
    """扫描作品目录：只收图片、排除 `_` 前缀，按 mtime 倒序，最多 limit 张。"""
    root = Path(root)
    files = []
    if root.is_dir():
        for p in root.iterdir():
            try:
                if not p.is_file() or p.name.startswith("_") or p.suffix.lower() not in WORKS_EXTS:
                    continue
            except OSError:
                continue
            files.append(p)
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[:limit], len(files)


def _work_meta(p: Path) -> dict:
    """单个作品的展示信息；尺寸读不出时记「无法读取」，不阻断列表。"""
    st = p.stat()
    size = st.st_size
    try:
        with Image.open(p) as im:
            dims = f"{im.size[0]}×{im.size[1]}"
    except Exception:
        dims = "无法读取"
    size_text = f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024 else f"{size / 1024:.0f} KB"
    return {
        "path": str(p), "name": p.name,
        "time": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "dims": dims, "size": size_text,
    }


def _is_deletable_work(path, root=None) -> bool:
    """只允许删 outputs 内、非 `_` 前缀的图片文件。"""
    root = Path(root or OUTPUTS_DIR)
    try:
        p = Path(path).resolve()
        p.relative_to(root.resolve())
    except Exception:
        return False
    return p.is_file() and p.suffix.lower() in WORKS_EXTS and not p.name.startswith("_")


# ============================================================
# v82：创作助手就是首页（快速开始入口已删，侧栏第一项即入口）
# ============================================================


def _style_sample_info(index):
    if not isinstance(index, int) or index < 0 or index >= len(STYLE_SAMPLES):
        return None, None
    label, path = STYLE_SAMPLES[index]
    if not path.is_file():
        return None, None
    return label, str(path)


def _pick_style_sample(evt: gr.SelectData):
    index = evt.index
    if isinstance(index, (list, tuple)):
        index = index[0] if index else -1
    label, path = _style_sample_info(index)
    if not path:
        return gr.update(), "⚠️ 示例图暂不可用，请直接上传自己的图片。"
    return path, f"✅ 已放入「{label}」示例图；选个风格，点「🎨 开始生成」。"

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
        return "⚠️ 请先上传并处理图片"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    path = OUTPUTS_DIR / f"adjust_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"✅ 已保存到本地：{path.name}"


def ai_auto_tune(img):
    """一键 AI 自动调色。失败时保留滑块和结果图，只更新诊断框。"""
    if img is None:
        gr.Warning("⚠️ 请先上传图片再开始处理")
        return [gr.update() for _ in range(6)] + [gr.update(), "⚠️ 请先上传图片"]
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

def stylize_image(img, style_name, extra, use_refs=True):
    """风格渲染（99 号：取消轻量/彻底，固定标准渲染口径）。"""
    if img is None:
        gr.Warning("⚠️ 请先上传图片再开始生成")
        return gr.update(), "⚠️ 请先上传图片"
    try:
        style_prompt = style_lab.get_style_prompt(style_name)
    except style_lab.StyleLabError as e:
        gr.Warning(f"❌ {e}")
        return gr.update(), f"❌ 风格不存在：{e}"

    # 风格参考图：开关关闭时不读文件；开启时取前 2 张，读取失败就当 0 张
    refs = []
    if use_refs:
        try:
            for p in style_lab.get_style_refs(style_name, limit=2):
                try:
                    refs.append(Image.open(p).convert("RGB"))
                except Exception:
                    continue
        except Exception:
            refs = []

    try:
        result = stylize.stylize(img, style_prompt, extra=extra or "", style_refs=refs)
    except StylizeError as e:
        gr.Warning(f"❌ {e}")
        return gr.update(), f"❌ 风格渲染失败：{e}"
    ref_text = f"参考图 {len(refs)} 张" if use_refs else "参考图已关闭"
    return result, f"✅ 已生成「{style_name}」风格（{ref_text}）"


def _style_compare_update(before, after, status):
    """只有生成成功才展开原图/成品对照；失败或缺图时保持收起。"""
    if before is None or after is None or not status or not status.startswith("✅"):
        return gr.update(visible=False), gr.update(), gr.update()
    return gr.update(visible=True), before, after


def _hide_style_compare():
    """换输入图时收起旧对照，避免拿旧结果对新图。"""
    return gr.update(visible=False)


def send_to_color(img):
    """把结果图送到智能调色 Tab 并自动切换。"""
    return img, gr.update(selected="color")


def save_stylize(img, style_name):
    if img is None:
        return "⚠️ 请先生成风格化结果再保存"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    safe_style = style_name.replace("/", "_").replace("\\", "_") or "风格"
    path = OUTPUTS_DIR / f"stylize_{safe_style}_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"✅ 已保存到本地：{path.name}"


# ============================================================
# 梗图工坊
# ============================================================

def upload_character(img, name):
    """上传角色定妆图到 characters/ 目录。返回 (状态, meme_role dropdown update)。"""
    if img is None:
        return "⚠️ 请先上传角色定妆图", gr.update()
    if not name or not name.strip():
        return "⚠️ 请填写角色名称", gr.update()
    try:
        path = meme.save_character(img, name.strip())
    except Exception as e:
        return f"❌ 保存角色失败：{e}", gr.update()
    chars = meme.list_characters()
    update = gr.update(choices=chars, value=chars[0] if chars else None)
    return f"✅ 已保存角色：{path}", update


def _import_element(img, name, description, source=""):
    """校验并导入元素。返回 (状态文案, 是否成功)；同名拒绝、不覆盖。"""
    if not name or not name.strip():
        gr.Warning("⚠️ 名字不能为空")
        return "⚠️ 名字不能为空", False
    name = name.strip()
    try:
        existing = {e.get("name") for e in elements.list_elements()}
    except Exception:
        existing = set()
    if name in existing:
        gr.Warning(f"⚠️ 元素「{name}」已存在，请换个名字")
        return f"⚠️ 元素「{name}」已存在，请换个名字", False
    if img is None:
        gr.Warning("⚠️ 请先上传元素图")
        return "⚠️ 请先上传元素图", False
    try:
        if isinstance(img, Image.Image):
            pil = img
        else:
            pil = Image.open(img)
        pil.load()
    except Exception:
        gr.Warning("❌ 图片无法读取")
        return "❌ 图片无法读取", False
    safe = elements._safe_filename(name)
    if not safe or not safe.strip():
        gr.Warning("⚠️ 名字无法生成文件名")
        return "⚠️ 名字无法生成文件名", False
    try:
        elements.save_element(name, (description or "").strip(), pil, source=source)
    except Exception as e:
        gr.Warning(f"❌ 保存失败：{e}")
        return f"❌ 保存失败：{e}", False
    return f"✅ 已导入元素：{name}", True


def _delete_element_safe(name):
    """删除元素：返回 (状态文案, 是否成功)。找不到或写入失败都不抛异常。"""
    if not name:
        return "⚠️ 删除失败：元素不存在", False
    try:
        ok = elements.delete_element(name)
    except Exception as e:
        return f"❌ 删除失败：{e}", False
    if not ok:
        return "⚠️ 删除失败：元素不存在", False
    return f"🗑 已删除元素：{name}", True


def _update_element(name, description, new_img, source=None):
    """编辑元素：名字只读，更新梗说明/来源/图片。返回 (状态文案, 是否成功)。

    source=None 时保留原来源（兼容旧调用）；传空串表示清空来源。
    """
    if not name or not name.strip():
        return "⚠️ 元素不存在", False
    name = name.strip()
    try:
        names = {e.get("name") for e in elements.list_elements()}
    except Exception:
        names = set()
    if name not in names:
        return "⚠️ 元素不存在", False
    img = None
    if new_img is not None:
        try:
            if isinstance(new_img, Image.Image):
                img = new_img
            else:
                img = Image.open(new_img)
            img.load()
        except Exception:
            gr.Warning("❌ 图片无法读取")
            return "❌ 图片无法读取", False
    try:
        elements.save_element(name, description or "", img, source=source)
    except Exception as e:
        gr.Warning(f"❌ 保存失败：{e}")
        return f"❌ 保存失败：{e}", False
    return f"✅ 已更新元素：{name}", True


def _elem_edit_prefill(idx, meta):
    """编辑入口校验：返回 (状态文案, 是否可编辑, 名字, 当前说明)。"""
    if idx is None:
        return "⚠️ 请先点击一张卡片", False, "", ""
    if idx >= len(meta) or meta[idx]["kind"] != "element":
        return "⚠️ 只能编辑元素，角色请在角色管理中处理", False, "", ""
    name = meta[idx]["name"]
    try:
        elem, _ = elements.load_element(name)
    except Exception as e:
        return f"❌ 加载元素失败：{e}", False, "", ""
    return f"✏️ 正在编辑元素：{name}", True, elem["name"], elem.get("description", "")


def _elem_edit_prefill_full(idx, meta):
    """补充来源的编辑预填；返回 (状态, 是否可编辑, 名字, 说明, 来源)。"""
    status, ok, name, desc = _elem_edit_prefill(idx, meta)
    if not ok:
        return status, ok, name, desc, ""
    try:
        elem, _ = elements.load_element(name)
    except Exception as e:
        return f"❌ 加载元素失败：{e}", False, "", "", ""
    return status, ok, name, desc, elem.get("source", "")


def _format_element_source(source):
    """详情来源文案：有值显示原样，空显示「未记录」。"""
    text = (source or "").strip()
    return f"来源：{text}" if text else "来源：未记录"


def _elem_empty_message():
    """按当前来源筛选返回空态文案；不读取数据库。"""
    if _ELEM_SOURCE_FILTER == "with_source":
        return ("### 🔎 有来源：当前没有元素\n\n"
                "切到「未记录」给元素补来源，或导入带来源的新元素。")
    if _ELEM_SOURCE_FILTER == "no_source":
        return ("### ✅ 未记录：没有待补元素\n\n"
                "所有元素都已记录来源，切回「有来源」或「全部」继续浏览。")
    return ("### 🎭 还没有元素 / 角色\n\n"
            "在「创作工坊 · ②设计」生成定妆图后点「保存到元素库」，卡片会出现在这里。")


def _locate_element(query, meta):
    """快速定位：返回 (状态文案, 是否定位成功, 索引)。精确优先，其次大小写不敏感子串。"""
    q = (query or "").strip()
    if not q:
        return "⚠️ 请输入元素名", False, None
    exact = [i for i, m in enumerate(meta) if m.get("name") == q]
    matches = exact or [i for i, m in enumerate(meta)
                        if q.lower() in (m.get("name") or "").lower()]
    if not matches:
        return f"⚠️ 未找到元素：{q}", False, None
    if len(matches) == 1:
        return f"🔍 已定位：{meta[matches[0]].get('name')}", True, matches[0]
    names = [meta[i].get("name", "") for i in matches[:3]]
    suffix = "…" if len(matches) > 3 else ""
    return f"⚠️ 找到 {len(matches)} 个匹配：{'、'.join(names)}{suffix}", False, None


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
        gr.Warning("⚠️ 还没有提示词：先点「✨ AI 写提示词」或展开「📝 查看 / 编辑提示词」手动填写")
        return current_prompt or ""
    if not suggestion or not suggestion.strip():
        gr.Warning("⚠️ 请先在「修改提示词」里写一句修改建议")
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
        return "⚠️ 请先生成角色定妆图再保存", gr.update()
    if not name or not name.strip():
        return "⚠️ 请填写角色名称", gr.update()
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
        return "⚠️ 请先生成图片再保存"
    if not name or not name.strip():
        return "⚠️ 请填写元素名称"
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
        gr.Warning("⚠️ 请先选择主角角色")
        return None, "⚠️ 请先选择主角角色"
    if not meme.load_character_file_exists(role_name):
        gr.Warning(f"⚠️ 角色「{role_name}」未注册：请先上传定妆图")
        return None, f"⚠️ 角色「{role_name}」未注册：请先上传定妆图"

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
        gr.Warning(f"❌ {e}")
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


# 资产浏览：无参考图项统一使用的占位图
PLACEHOLDER_ASSET = str(BASE_DIR / "assets" / "placeholder_asset.png")

# 每个风格允许的参考图上限（渲染仍只取前 2 张）
MAX_STYLE_REFS = 6


def _build_style_browser_items():
    """风格库浏览：返回 (Gallery items, 风格名顺序列表)。

    有参考图用第一张参考图，无参考图（多为内置风格）用统一占位图。
    """
    items = []
    names = []
    for brief in style_lab.list_styles():
        name = brief["name"]
        names.append(name)
        media = PLACEHOLDER_ASSET
        refs = []
        try:
            refs = style_lab.get_style_refs(name)
            if refs:
                media = str(refs[0])
        except Exception:
            refs = []
        caption = style_lab.indented_name(brief)
        if refs:
            caption = f"{caption} · {len(refs)}图"
        items.append((media, caption))
    return items, names


def _build_elem_browser_items():
    """元素角色库浏览：元素(elements) + 角色(characters)。

    返回 (Gallery items, 元数据列表)，元数据每项 {"kind","name"}，caption 标注类型。
    筛选：all / with_source / no_source；排序：name 升序，recent 按 updated_at → created_at 降序。
    角色只在 all 模式下追加。
    """
    items = []
    meta = []
    # 元素：先按来源筛选
    elems = elements.list_elements()
    if _ELEM_SOURCE_FILTER in ("with_source", "no_source"):
        has_source = lambda e: bool((e.get("source") or "").strip())
        if _ELEM_SOURCE_FILTER == "with_source":
            elems = [e for e in elems if has_source(e)]
        else:
            elems = [e for e in elems if not has_source(e)]
    if _ELEM_SORT_MODE == "recent":
        elems = sorted(elems, key=lambda e: e.get("name", ""))
        elems.sort(key=lambda e: e.get("updated_at") or e.get("created_at") or "",
                   reverse=True)
    for e in elems:
        name = e["name"]
        media = PLACEHOLDER_ASSET
        ref = e.get("reference_filename", "")
        if ref:
            p = elements.ELEM_DIR / ref
            if p.exists():
                media = str(p)
        items.append((media, f"[元素] {name}"))
        meta.append({"kind": "element", "name": name,
                     "description": (e.get("description") or "").strip(),
                     "source": (e.get("source") or "").strip()})
    # 角色：只在「全部」筛选下出现
    if _ELEM_SOURCE_FILTER == "all" and meme.CHAR_DIR.exists():
        for f in sorted(meme.CHAR_DIR.iterdir()):
            if f.suffix.lower() in meme.SUPPORTED_EXT:
                items.append((str(f), f"[角色] {f.stem}"))
                meta.append({"kind": "character", "name": f.stem, "description": ""})
    return items, meta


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
    gr.Warning("❌ AI 整体生成提示词失败，已回退规则拼接")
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
        return "⚠️ 请填写元素名称"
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
    """保存梗图成品到本地。"""
    if img is None:
        return "⚠️ 请先生成梗图再保存"
    OUTPUTS_DIR.mkdir(exist_ok=True)
    path = OUTPUTS_DIR / f"meme_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    img.save(path, quality=95)
    return f"✅ 已保存到本地：{path.name}"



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
        gr.Warning(f"❌ {e}")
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
        gr.Warning("⚠️ 请先点「✨ 整体生成总提示词」")
        return gr.update(), "⚠️ 还没有总提示词", ws, gr.update(), gr.update()
    gr.Info("🖼️ 正在生成预览...")
    try:
        from modules.image_providers import generate_image
        refs = _collect_refs(role_name, scene_st, elem_names)
        img = generate_image(provider, prompt, refs, size="2K")
    except Exception as e:
        gr.Warning(f"❌ 预览生成失败：{e}")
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
        gr.Warning("⚠️ 请先生成预览")
        return gr.update(), "⚠️ 请先生成预览", ws
    fb = str(feedback or "").strip()
    if not fb:
        gr.Warning("⚠️ 请填写修改意见")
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
        gr.Warning("⚠️ 请先生成预览再定稿")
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

# —— 视觉皮肤变量（蓝调黑主区 + 淡蓝侧栏，改色只改变量值，不改结构）——
CUSTOM_CSS = """
:root{
  /* ===== 奶油暖白主区 ===== */
  --is-bg:#F7F4EE; --is-card:#FFFFFF; --is-inner:#FCFAF5; --is-input:#FCFAF5;
  --is-line:#E8E2D6; --is-line2:#D9D1C2;
  --is-ink:#2E3A44; --is-ink2:#7A8794; --is-ink3:#A8A294;
  --is-accent:#3E8CC9; --is-accent-d:#3579B0; --is-teal:#43A8BE;
  --is-grad:linear-gradient(135deg,#3E8CC9,#43A8BE);
  --is-orange:#E8985A; --is-ok:#4FA87C; --is-radius:14px;
  --is-shadow:0 1px 2px rgba(90,72,40,.06),0 12px 26px rgba(90,72,40,.08);
  /* ===== 淡蓝侧栏（保持不变） ===== */
  --is-side:#E1EEF9; --is-side-line:#D2E1F0;
  --is-side-ink:#1E3A52; --is-side-ink2:#58748E; --is-side-ink3:#8BA3B8;
}
/* ===== 全局基色（奶油暖白） ===== */
body,.gradio-container{background:var(--is-bg)!important;max-width:100%!important;color:var(--is-ink)!important}
h1,h2,h3,h4,p,span,div,li{color:var(--is-ink)}
h1,h2,h3,h4{color:var(--is-ink)!important}
/* ===== 卡片 / 容器 / 表单 ===== */
.gr-accordion,.gr-box,.block,.form,.gr-form,.gr-group,.gr-panel{
  background:var(--is-card)!important;border:1px solid var(--is-line)!important;
  border-radius:var(--is-radius)!important;box-shadow:var(--is-shadow)!important;color:var(--is-ink)!important}
label,.label-wrap,span.label,.gr-box > label{color:var(--is-ink2)!important}
/* ===== 输入框 / 文本域 / 下拉 ===== */
.gr-input,.gr-textbox textarea,input[type="text"],input[type="number"],textarea{
  background:var(--is-input)!important;border:1px solid var(--is-line)!important;
  border-radius:10px!important;color:var(--is-ink)!important}
input::placeholder,textarea::placeholder{color:var(--is-ink3)!important}
input:focus,textarea:focus{border-color:var(--is-accent)!important;box-shadow:0 0 0 3px rgba(62,140,201,.18)!important}
.gr-dropdown,.gr-dropdown .wrap,.gr-dropdown .container,.gr-dropdown-inner,ul.options{
  background:var(--is-input)!important;border-color:var(--is-line)!important;color:var(--is-ink)!important}
/* ===== 上传 / 预览 / 图片内嵌区 ===== */
.upload-container,.image-container,.image-frame,.gr-image{
  background:var(--is-inner)!important;border-color:var(--is-line)!important;}
/* ===== 按钮 ===== */
.gr-button-primary,button.primary,.gr-button.lg.primary{
  background:var(--is-grad)!important;color:#fff!important;border:none!important;
  border-radius:var(--is-radius)!important}
.gr-button-primary:hover{filter:brightness(1.08)!important}
.gr-button-secondary,button.secondary{
  background:var(--is-card)!important;border:1px solid var(--is-line2)!important;color:var(--is-accent)!important}
.gr-button-secondary:hover{background:rgba(62,140,201,.16)!important}
/* ===== Tab 选中 ===== */
.tabs-bar > .selected,.tab-nav button.selected,
button[role="tab"][aria-selected="true"],.tab-button[aria-selected="true"]{
  color:var(--is-accent)!important;border-bottom:2px solid var(--is-accent)!important}
button[role="tab"]{color:var(--is-ink2)!important}
/* ===== 滚动条 ===== */
*::-webkit-scrollbar{width:8px;height:8px}
*::-webkit-scrollbar-thumb{background:var(--is-line2)!important;border-radius:8px}
*::-webkit-scrollbar-track{background:var(--is-bg)!important}

/* ===== 淡蓝侧栏（覆盖默认深色） ===== */
.sidebar,.gradio-sidebar{
  background:var(--is-side)!important;border-right:1px solid var(--is-side-line)!important}
.sidebar label,.sidebar .label-wrap,.sidebar .sidebar-section-title{color:var(--is-side-ink2)!important}
.sidebar .gr-button,.sidebar button{
  background:#fff!important;border:1px solid var(--is-side-line)!important;
  color:var(--is-side-ink)!important;border-radius:8px!important}
.sidebar .gr-button:hover{background:#F2F8FE!important}
.sidebar p,.sidebar li,.sidebar span,.sidebar div{color:var(--is-side-ink2)!important}
.sidebar h1,.sidebar h2,.sidebar h3,.sidebar h4,.sidebar strong{color:var(--is-side-ink)!important}
.sidebar hr{border-color:var(--is-side-line)!important}
/* 侧栏内的图片/上传区不做深色内嵌 */
.sidebar .image-container,.sidebar .upload-container{background:transparent!important}

/* ===== 圆形头像 ===== */
.avatar-box{max-width:96px!important;margin:0 auto!important}
.avatar-box .image-container,.avatar-box img,.avatar-box [data-testid="image"]{
  width:84px!important;height:84px!important;border-radius:50%!important;
  object-fit:cover!important;border:2.5px solid #fff!important;
  box-shadow:0 5px 16px rgba(30,58,82,.2)!important}
.avatar-box .icon-button-wrapper,.avatar-box .button-row,
.avatar-box [data-testid="download-button"],.avatar-box .clear-button{
  display:none!important}
.avatar-name{text-align:center;font-size:14.5px;font-weight:700;color:var(--is-side-ink)!important;margin-top:9px}
.avatar-sub{text-align:center;font-size:10.5px;color:var(--is-side-ink3)!important;margin-top:2px}

/* ===== 103：点头像换图（透明按钮盖在 84×84 圆图上） ===== */
.avatar-wrap{position:relative!important}
#avatar_hit{position:absolute!important;left:25px!important;top:0!important;
  width:84px!important;height:84px!important;border-radius:50%!important;min-width:0!important;
  background:transparent!important;border:none!important;box-shadow:none!important;padding:0!important;
  z-index:6!important;cursor:pointer!important;color:transparent!important;font-size:0!important}
#avatar_hit::after{content:"更换";position:absolute;left:50%;bottom:-2px;transform:translateX(-50%);
  background:rgba(23,52,80,.72);color:#fff;font-size:11px;line-height:1;padding:4px 9px;border-radius:999px;
  opacity:0;transition:opacity .15s;white-space:nowrap}
.avatar-wrap:hover #avatar_hit::after,#avatar_hit:focus-visible::after{opacity:1}
.avatar-wrap:hover #avatar_hit{box-shadow:0 0 0 2px rgba(62,140,201,.55) inset!important}
/* 头像图自己不再接点击（避免点开 Gradio 预览浮层） */
.avatar-box [data-testid="image"],.avatar-box img{pointer-events:none!important}

/* ===== 103：更换头像浮层（遮罩用超大 box-shadow，避开 transform 包含块问题） ===== */
#avatar_dialog{position:fixed!important;left:50%!important;top:50%!important;transform:translate(-50%,-50%)!important;
  width:min(560px,92vw)!important;max-height:86vh!important;overflow:auto!important;z-index:1600!important;
  background:#fff!important;border-radius:18px!important;padding:18px 20px!important;
  box-shadow:0 28px 80px rgba(23,52,80,.32),0 0 0 9999px rgba(23,52,80,.22)!important}
/* Gradio 会把 elem_id 同时挂在外层 gr-group 和内层容器上：内层只做普通流式，否则高度塌成一条 */
#avatar_dialog #avatar_dialog{position:static!important;left:auto!important;top:auto!important;
  transform:none!important;width:auto!important;height:auto!important;max-height:none!important;
  overflow:visible!important;background:transparent!important;border-radius:0!important;
  padding:0!important;box-shadow:none!important;z-index:auto!important}
#avatar_dialog > div{background:transparent!important;border:none!important}
.av-title{font-size:16px;font-weight:700;color:#1f3a52}
#avatar_head{background:transparent!important;border:none!important;box-shadow:none!important;padding:0!important}
.av-sub{font-size:12px;color:#7a8fa3;margin-top:2px}
.av-sep{text-align:center;font-size:12px;color:#9ab1c4;margin:6px 0}
#avatar_dialog button{min-height:34px!important}
#avatar_upload{max-width:320px!important;margin:0 auto!important}
#avatar_gallery{max-height:210px!important}
/* 103-fix：去掉 Gallery 的「Gallery」角标、右上角工具与每张的删除按钮（只做展示+点选） */
#avatar_gallery label,#avatar_gallery .icon-button-wrapper,#avatar_gallery .delete-button,
#avatar_gallery .top-panel{display:none!important}
#avatar_msg p{margin:2px 0 0!important;font-size:12px!important;color:#58748e!important}

/* ===== 侧栏修复：容器透明，去掉深色卡片（写在原 .block 规则之后） ===== */
.sidebar .block,
.sidebar .wrap,
.sidebar .prose,
.sidebar .image-container,
.sidebar .image-frame,
.sidebar .gr-image,
.sidebar .gr-box,
.sidebar .form,
.sidebar .gr-form,
.sidebar .gr-group,
.sidebar .gr-panel,
.sidebar .gr-accordion{
  background:transparent!important;
  border:none!important;
  box-shadow:none!important;
  border-radius:0!important;
}
.sidebar-content,
.sidebar .column{background:transparent!important}
/* 头像：只让图片本身圆形 + 白边框，外层容器透明 */
.avatar-box img{
  width:84px!important;height:84px!important;object-fit:cover!important;
  border-radius:50%!important;border:2.5px solid #fff!important;
  box-shadow:0 5px 16px rgba(30,58,82,.2)!important;
}
/* 侧栏文字统一深色 */
.sidebar .avatar-name,
.sidebar strong{color:#1E3A52!important}
.sidebar .avatar-sub{color:#8BA3B8!important}
.sidebar .prose,
.sidebar .prose p,
.sidebar .prose div,
.sidebar .prose span{color:#58748E!important}
/* 导航按钮保持白色（再次确认，防止被全局规则带深） */
.sidebar button.sidebar-nav{
  background:#fff!important;border:1px solid #D2E1F0!important;
  color:#1E3A52!important;
}
.sidebar button.sidebar-nav:hover{background:#F2F8FE!important}
.sidebar hr{border-color:#D2E1F0!important}

/* ===== 标签修复：去色块，文字用次强调色（跟随主题变量） ===== */
[data-testid="block-info"],
[data-testid="block-label"]{
  background:transparent!important;
  border:none!important;
  box-shadow:none!important;
  color:var(--is-ink2)!important;
}
[data-testid="block-label"] span,
[data-testid="block-label"] svg{
  background:transparent!important;
  color:var(--is-ink2)!important;
}
/* 兜底：更高优先级，防止个别组件继承偏暗色 */
.form [data-testid="block-label"],
.block [data-testid="block-info"]{color:var(--is-ink2)!important}

/* ===== v34：滑块轨道暖灰化 + 清除残留浅色边框 ===== */
/* 滑块重置按钮：去掉浅色描边，保持透明 */
.sidebar .reset-button,
.reset-button{
  border-color:transparent!important;
  background:transparent!important;
  box-shadow:none!important;
}
/* 原生 range：清除默认外观，轨道用暖灰细线 */
input[type="range"]{
  -webkit-appearance:none!important;
  appearance:none!important;
  background:transparent!important;
}
input[type="range"]::-webkit-slider-runnable-track{
  height:5px!important;
  border-radius:5px!important;
  background:var(--is-line)!important;
  border:none!important;
}
/* 手柄：品牌蓝圆形 + 白色描边，在暖灰轨道上清晰 */
input[type="range"]::-webkit-slider-thumb{
  -webkit-appearance:none!important;
  appearance:none!important;
  width:16px!important;
  height:16px!important;
  border-radius:50%!important;
  background:#3E8CC9!important;
  border:2px solid #fff!important;
  margin-top:-5.5px!important;
  box-shadow:0 2px 6px rgba(90,72,40,.25)!important;
}
/* Firefox 内核兜底（系统默认浏览器一般为 Chromium，这里仅保险） */
input[type="range"]::-moz-range-track{
  height:5px;border-radius:5px;background:var(--is-line);border:none;
}
input[type="range"]::-moz-range-thumb{
  width:14px;height:14px;border-radius:50%;
  background:#3E8CC9;border:2px solid #fff;
}

/* ===== v35：侧栏三大模块一级导航 ===== */
/* 隐藏主区顶部 Tab 标签条（导航已移到侧栏） */
#main_tabs > .tab-wrapper{display:none!important}

/* 模块导航：透明底、深色字，横向「图标 + 名称」 */
.sidebar button.module-nav{
  display:flex!important;
  align-items:center;
  gap:11px;
  justify-content:flex-start;
  background:transparent!important;
  border:none!important;
  box-shadow:none!important;
  color:#58748E!important;
  font-weight:600;
  font-size:14px;
  padding:11px 13px!important;
  border-radius:11px!important;
  margin-bottom:4px;
  cursor:pointer;
}
/* 图标占位：颜色随 currentColor，具体形状由各 nav-* 的 mask 指定 */
.sidebar button.module-nav::before{
  content:'';
  width:21px;
  height:21px;
  background:currentColor;
  flex:none;
}
.sidebar button.nav-color::before{
  -webkit-mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cg%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%3E%3Cline%20x1='4'%20y1='7'%20x2='20'%20y2='7'/%3E%3Ccircle%20cx='9'%20cy='7'%20r='2.2'/%3E%3Cline%20x1='4'%20y1='12'%20x2='20'%20y2='12'/%3E%3Ccircle%20cx='15'%20cy='12'%20r='2.2'/%3E%3Cline%20x1='4'%20y1='17'%20x2='20'%20y2='17'/%3E%3Ccircle%20cx='11'%20cy='17'%20r='2.2'/%3E%3C/g%3E%3C/svg%3E") center/contain no-repeat;
  mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cg%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%3E%3Cline%20x1='4'%20y1='7'%20x2='20'%20y2='7'/%3E%3Ccircle%20cx='9'%20cy='7'%20r='2.2'/%3E%3Cline%20x1='4'%20y1='12'%20x2='20'%20y2='12'/%3E%3Ccircle%20cx='15'%20cy='12'%20r='2.2'/%3E%3Cline%20x1='4'%20y1='17'%20x2='20'%20y2='17'/%3E%3Ccircle%20cx='11'%20cy='17'%20r='2.2'/%3E%3C/g%3E%3C/svg%3E") center/contain no-repeat;
}
.sidebar button.nav-style::before{
  -webkit-mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cg%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20stroke-linejoin='round'%3E%3Cpath%20d='M15.5%204.5%2019.5%208.5%209%2019%204%2020%205%2015Z'/%3E%3Cpath%20d='M13.5%206.5%2017.5%2010.5'/%3E%3C/g%3E%3C/svg%3E") center/contain no-repeat;
  mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cg%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20stroke-linejoin='round'%3E%3Cpath%20d='M15.5%204.5%2019.5%208.5%209%2019%204%2020%205%2015Z'/%3E%3Cpath%20d='M13.5%206.5%2017.5%2010.5'/%3E%3C/g%3E%3C/svg%3E") center/contain no-repeat;
}
.sidebar button.nav-studio::before{
  -webkit-mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cg%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20stroke-linejoin='round'%3E%3Cpolygon%20points='12,3%2020,7.5%2012,12%204,7.5'/%3E%3Cpolyline%20points='4,12%2012,16.5%2020,12'/%3E%3Cpolyline%20points='4,16%2012,20.5%2020,16'/%3E%3C/g%3E%3C/svg%3E") center/contain no-repeat;
  mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cg%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20stroke-linejoin='round'%3E%3Cpolygon%20points='12,3%2020,7.5%2012,12%204,7.5'/%3E%3Cpolyline%20points='4,12%2012,16.5%2020,12'/%3E%3Cpolyline%20points='4,16%2012,20.5%2020,16'/%3E%3C/g%3E%3C/svg%3E") center/contain no-repeat;
}
/* 创作 Agent：星芒 + 小星 */
.sidebar button.nav-agent::before{
  -webkit-mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cpath%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20stroke-linejoin='round'%20d='M12%203l1.9%205.1L19%2010l-5.1%201.9L12%2017l-1.9-5.1L5%2010l5.1-1.9z'/%3E%3Cpath%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20d='M18.5%2015.5l.8%202.2%202.2.8-2.2.8-.8%202.2-.8-2.2-2.2-.8%202.2-.8z'/%3E%3C/svg%3E") center/contain no-repeat;
  mask:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2024%2024'%3E%3Cpath%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20stroke-linejoin='round'%20d='M12%203l1.9%205.1L19%2010l-5.1%201.9L12%2017l-1.9-5.1L5%2010l5.1-1.9z'/%3E%3Cpath%20fill='none'%20stroke='%23000'%20stroke-width='1.8'%20stroke-linecap='round'%20d='M18.5%2015.5l.8%202.2%202.2.8-2.2.8-.8%202.2-.8-2.2-2.2-.8%202.2-.8z'/%3E%3C/svg%3E") center/contain no-repeat;
}
/* 未选中 hover：淡蓝侧栏上的轻微深色雾 */
.sidebar button.module-nav:hover{
  background:rgba(30,58,82,.07)!important;
}
/* 选中当前模块：蓝青渐变 + 白字白图标 + 蓝色光晕 */
.sidebar button.module-nav.active{
  background:linear-gradient(135deg,#3E8CC9,#43A8BE)!important;
  color:#fff!important;
  box-shadow:0 8px 18px rgba(62,140,201,.42)!important;
}
.sidebar button.module-nav.active::before{background:#fff}
/* 分组小标题：创作 / 高级模式 / 资产 */
.sidebar .sidebar-section-title{
  font-size:10.5px!important;
  letter-spacing:1.4px;
  color:#8BA3B8!important;
  margin:14px 8px 8px!important;
}
/* v82：手动微调 · 高级模式 这组明显更淡，弱化三模块入口 */
.sidebar .sidebar-adv-title{
  font-size:10px!important;letter-spacing:1px;color:#9db3c6!important;
  margin:20px 8px 6px!important;opacity:.85;
}
.sidebar button.nav-color,.sidebar button.nav-style,.sidebar button.nav-studio{
  font-weight:500!important;opacity:.88;
}
/* v82-4：顶栏「真实 / 演练」模式按钮 */
#agent_mode{width:auto!important;min-width:0!important;height:30px!important;min-height:30px!important;
  padding:0 12px!important;border-radius:999px!important;font-size:12px!important;
  font-weight:600!important;background:#f4f9fd!important;color:#35709c!important;
  border:1px solid #dbeafa!important;box-shadow:none!important}
#agent_mode:hover{background:#e8f3fc!important;border-color:#b9d7ee!important}
/* v82-4：手动三 Tab 顶部的「高级模式」细条 */
.adv-bar{display:flex!important;align-items:center!important;gap:10px!important;
  flex-wrap:nowrap!important;margin:0 0 12px!important;padding:6px 12px!important;
  background:#f7fbfe!important;border:1px dashed #cfe1f0!important;border-radius:10px!important}
.adv-note{flex:1 1 auto!important;min-width:0!important}
.adv-note p{margin:0!important;font-size:12px!important;color:#7d95a9!important;line-height:1.5!important}
.adv-note strong{color:#5b7c96!important;font-weight:700!important;letter-spacing:.06em!important}
.back-to-agent{flex:0 0 auto!important;width:auto!important;min-width:0!important;height:28px!important;
  min-height:28px!important;padding:0 12px!important;border-radius:999px!important;font-size:12px!important;
  font-weight:600!important;background:#fff!important;color:#2f6f9e!important;
  border:1px solid #d7e7f5!important;box-shadow:none!important}
.back-to-agent:hover{background:#edf6fd!important;border-color:#b6d5ee!important}

/* ===== v36：下拉弹出层文字透明修复（深底浅字，跟随主题变量） ===== */
/* 弹出层容器：用主题输入框底色替代默认纯白，边框/阴影跟随主题 */
div.options{
  background:var(--is-input)!important;
  border:1px solid var(--is-line)!important;
  border-radius:10px!important;
  box-shadow:var(--is-shadow)!important;
}
/* 选项列表透明，露出弹出层底色 */
ul.option-list{background:transparent!important;}
/* 单个选项：覆盖 Tailwind 浅灰底，透明底 + 主题主文字色，保证清晰可读 */
li.item{
  background:transparent!important;
  color:var(--is-ink)!important;
}
/* hover / 键盘高亮 / 当前选中：品牌蓝半透明底 + 主文字色 */
li.item:hover,
li.item.active,
li.item.selected{
  background:rgba(62,140,201,.20)!important;
  color:var(--is-ink)!important;
}
/* 选中项的 ✓ 标记用品牌蓝，增强“已选中”辨识度 */
li.item.selected span{color:var(--is-accent)!important;}
/* 选项内文字容器与标记默认继承，防止被全局规则带成透明或错误颜色 */
li.item span,
li.item .inner-item{color:inherit!important;}

/* ===== v37：奶油暖白收尾（下拉选择框兜底 + 空区留白 + 残留深色清除） ===== */
/* 下拉选择框 .wrap 浅色兜底（限定 combobox，避免宽泛 .wrap 误伤其他组件） */
.container > .wrap:has(input[role=combobox]){
  background:var(--is-input)!important;
  border:1px solid var(--is-line)!important;
  border-radius:10px!important;
  color:var(--is-ink)!important;
}
/* 空上传区：虚线暖边 + 暖白内底，把大块留白变成有边界的占位，不显空洞 */
.upload-container{
  background:var(--is-inner)!important;
  border:1px dashed var(--is-line2)!important;
  border-radius:11px!important;
}
/* 已装入图片的容器：暖白内底 + 实线细边 */
.image-container,.image-frame,.gr-image{
  background:var(--is-inner)!important;
  border:1px solid var(--is-line)!important;
}
/* 占位提示文字：上传区用 ink2 保证可读，图片容器内无文字保持 ink3 */
.image-container .upload-container *{color:var(--is-ink2)!important;}
.image-container *{color:var(--is-ink3)!important;}

/* ============================================================
   v38 前端体验改造
   ============================================================ */

/* ===== #53 图片预览自适应：完整显示不裁剪、不变形 ===== */
/* 图片框内图片 contain 等比缩放、完整呈现（Gradio 默认 scale-down 不放大，改 contain 填满更饱满） */
.image-frame img{object-fit:contain!important;}
/* 头像例外：保持 cover 填满圆形（特异性更高，覆盖上一条） */
.avatar-box .image-frame img{object-fit:cover!important;}
/* 画廊网格卡片：兜底 contain，防止任何 cover 裁切（组件参数也会显式设 object_fit=contain） */
.thumbnail-lg > img{object-fit:contain!important;}
/* 图片容器统一圆角，内容不溢出 */
.image-container{overflow:hidden;border-radius:12px;}

/* ===== #54 全局组件规范：统一高度 / 圆角 / 间距 / 按钮三态 ===== */
/* 常规按钮（排除侧栏导航）：统一高度 40px、圆角 11px、过渡动画 */
button.primary:not(.module-nav):not(.sidebar-nav),
button.secondary:not(.module-nav):not(.sidebar-nav){
  min-height:40px!important;border-radius:11px!important;font-weight:600!important;
  padding:0 18px!important;
  transition:transform .08s ease,box-shadow .15s ease,filter .15s ease,background .15s ease,border-color .15s ease!important;
}
/* 主按钮：渐变实底 + 柔和投影，hover 提亮、active 下沉、disabled 弱化 */
button.primary:not(.module-nav):not(.sidebar-nav){
  background:var(--is-grad)!important;color:#fff!important;border:none!important;
  box-shadow:0 6px 16px rgba(62,140,201,.30)!important;
}
button.primary:not(.module-nav):not(.sidebar-nav):hover{filter:brightness(1.07);box-shadow:0 9px 20px rgba(62,140,201,.38)!important}
button.primary:not(.module-nav):not(.sidebar-nav):active{transform:translateY(1px);filter:brightness(.97)}
button.primary:not(.module-nav):not(.sidebar-nav):disabled{opacity:.55;box-shadow:none;cursor:not-allowed;filter:none}
/* 次按钮：白底细边，hover 描边高亮、active 下沉、disabled 弱化 */
button.secondary:not(.module-nav):not(.sidebar-nav){
  background:var(--is-card)!important;border:1px solid var(--is-line2)!important;
  color:var(--is-accent)!important;box-shadow:none!important;
}
button.secondary:not(.module-nav):not(.sidebar-nav):hover{background:rgba(62,140,201,.10)!important;border-color:var(--is-accent)!important}
button.secondary:not(.module-nav):not(.sidebar-nav):active{transform:translateY(1px);background:rgba(62,140,201,.16)!important}
button.secondary:not(.module-nav):not(.sidebar-nav):disabled{opacity:.5;cursor:not-allowed}

/* 主操作大按钮：宽度贴合内容、给合理最小宽度，避免几个字占满一行 */
button.lg:not(.module-nav):not(.sidebar-nav){
  width:fit-content!important;
  min-width:200px!important;
}

/* 输入控件：下拉/单行输入统一最小高度 38px，圆角 10px */
.container > .wrap:has(input[role=combobox]),
input[type="text"],input[type="number"]{min-height:38px!important}
.gr-input,.gr-textbox textarea{border-radius:10px!important}

/* Radio 分段控件：紧凑胶囊，宽度贴合内容、不再撑满一行 */
fieldset .wrap:has(> label){
  background:var(--is-inner)!important;border:1px solid var(--is-line)!important;
  border-radius:10px!important;padding:3px!important;gap:3px;
  width:fit-content!important;
}
/* 选项：宽度由文字决定（不伸缩）+ 左右留白，紧凑不松散 */
fieldset .wrap:has(> label) > label{
  flex:0 0 auto!important;min-height:32px!important;padding:0 18px!important;
  border-radius:7px!important;margin:0!important;
  background:transparent!important;border:1px solid transparent!important;
  color:var(--is-ink2)!important;font-weight:600!important;cursor:pointer;
  display:flex!important;align-items:center;justify-content:center;
  transition:background .12s ease,color .12s ease,box-shadow .12s ease;
}
/* 隐藏原生 radio 圆点（保留键盘/提交功能） */
fieldset .wrap:has(> label) input{position:absolute!important;opacity:0!important;pointer-events:none!important}
/* 选中项：渐变实底 + 白字 + 轻投影 */
fieldset .wrap:has(> label) > label.selected{
  background:var(--is-grad)!important;color:#fff!important;
  box-shadow:0 3px 8px rgba(62,140,201,.32)!important;
}

/* ===== #51 设计区右列预览吸顶 ===== */
/* 滚动左列参数时，右列预览保持在视口内，不随页面滚走 */
.design-preview-col{
  position:sticky!important;
  top:12px;
  align-self:flex-start!important;
  height:fit-content!important;
}
/* 吸顶列内预览区保持足够高度，避免滚动时跳动 */
.design-preview-col .image-container{min-height:400px;}
/* 解除 Gradio 默认 .gradio-container 的 overflow:hidden，否则会截断 sticky 参考容器导致吸顶失效 */
.gradio-container.gradio-container-6-32-0{overflow:visible!important;}

/* ===== v42：④成品左栏去灰底 + 吸顶 ===== */
/* 灰底实测来自 Group 内层 .styler（Gradio 默认 #E5E7EB），只在④成品卡片内覆盖为页面米白 */
.final_card .styler{background:var(--is-bg)!important;}
/* 卡片自带的 overflow:hidden 会阻断 sticky，仅在④成品卡片内放开 */
.final_card,
.final_card .gr-group,
.final_card .styler{overflow:visible!important;}
/* 左栏：透明底 + 内容吸顶，避免拉成等高后 sticky 失效 */
.final_ctrl{
  background:transparent!important;
  border:none!important;
  box-shadow:none!important;
  position:sticky!important;
  top:12px!important;
  align-self:flex-start!important;
}

/* ===== v44：④成品区内小标题去卡片化 + 标题行动作居右 ===== */
.sec_title{
  background:transparent!important;
  border:none!important;
  box-shadow:none!important;
  padding:0!important;
  min-height:0!important;
}
.sec_title h4{
  margin:0 0 8px 0!important;
  font-size:15px!important;
  font-weight:700!important;
  color:var(--is-ink)!important;
  line-height:1.3!important;
}
/* 标题行：标题在左、动作按钮在右，垂直居中 */
.sec_head{align-items:center!important;}

/* ===== v45：合成区紧凑化 ===== */
/* 画面风格下拉限宽，不再撑满一行 */
.compose_style{max-width:440px!important;margin-left:0!important;margin-right:auto!important;}
/* 合成区两栏底边对齐，避免右侧空一截 */
.compose_col{align-self:stretch!important;}

/* v46：窄屏 1200 下成品区左栏两按钮保持单行，不撑高 */
/* 按钮自带 lg 类，其 min-width:200px 也带 !important，需用同等特异性的选择器压过 */
.final_btns button.lg:not(.module-nav):not(.sidebar-nav){flex:0 0 auto!important;white-space:nowrap!important;min-width:0!important;
  padding:6px 10px!important;font-size:13px!important;}
.final_btns{gap:8px!important;}

/* v47：页面级标题（透明，不占卡） */
.sec_page_title h3{margin:0!important;font-size:17px!important;font-weight:700!important;
  color:var(--is-ink)!important;letter-spacing:.2px;}
.sec_page_title{background:transparent!important;border:none!important;
  box-shadow:none!important;padding:0!important;margin:2px 0 10px!important;}

/* v47：说明文字（透明小字） */
.sec_note{background:transparent!important;border:none!important;box-shadow:none!important;
  padding:0!important;margin:0 0 10px!important;}
.sec_note p{margin:0!important;font-size:13px!important;color:var(--is-ink2)!important;line-height:1.7;}

/* v47：透明工具行（按钮 + 标题 + 按钮） */
.lib_head{align-items:center!important;gap:10px!important;
  background:transparent!important;border:none!important;box-shadow:none!important;padding:0!important;}
.lib_head > .block,.lib_head > .form,.lib_head .styler{
  background:transparent!important;border:none!important;box-shadow:none!important;padding:0!important;}
.lib_head .sec_title{margin:0!important;}
.lib_head button.lg:not(.module-nav):not(.sidebar-nav){flex:0 0 auto!important;white-space:nowrap!important;
  padding:8px 14px!important;font-size:13px!important;min-width:0!important;}

/* v48：合成区外层不再渲染冷灰底 */
.compose_body{background:transparent!important;border:none!important;box-shadow:none!important;}
.compose_body > .styler,.compose_body .styler{
  background:var(--is-bg)!important;border:none!important;box-shadow:none!important;}

/* v48：顶部工具条一行收口 */
.compose_top{align-items:flex-start!important;gap:14px!important;flex-wrap:wrap!important;}
.compose_style_col{flex:0 0 440px!important;max-width:440px!important;min-width:0!important;}
.compose_model_col{flex:0 0 220px!important;max-width:220px!important;min-width:0!important;}
.compose_note_col{flex:1 1 300px!important;min-width:0!important;}
.compose_note_col .sec_note{margin:6px 0 0!important;}

/* v48：场景 / 梗元素各成一张白卡 */
/* Gradio 的 Group 会把 elem_classes 同时挂到内外两层，flex/边框只加在外层，避免内层被 flex-basis:0 压扁 */
.compose_mid{gap:14px!important;align-items:stretch!important;flex-wrap:nowrap!important;}
.compose_panel{background:transparent!important;border:none!important;box-shadow:none!important;padding:0!important;}
.compose_mid > .compose_panel{flex-grow:1!important;flex-shrink:1!important;flex-basis:0!important;min-width:0!important;
  background:var(--is-card)!important;border:1px solid var(--is-line)!important;
  border-radius:var(--is-radius)!important;padding:14px 14px 12px!important;
  box-shadow:none!important;display:flex!important;flex-direction:column!important;}
.compose_mid > .compose_panel .styler{background:transparent!important;border:none!important;box-shadow:none!important;}
.compose_panel .sec_title{margin:0 0 10px!important;}

/* v48：窄屏两栏允许并排但收 gap */
@media (max-width:1320px){
  .compose_mid{gap:10px!important;}
  .compose_style_col{flex:0 0 380px!important;max-width:380px!important;}
  .compose_model_col{flex:0 0 200px!important;max-width:200px!important;}
}

/* v50：左栏输入卡（只做外框，内部控件样式保持原样） */
.panel_card{background:var(--is-card)!important;border:1px solid var(--is-line)!important;
  border-radius:var(--is-radius)!important;padding:6px 14px 12px!important;
  box-shadow:none!important;}
/* Gradio 会把 elem_classes 同时挂到 Group 内外两层，内层复位避免双层边框/内边距 */
.panel_card .panel_card{background:transparent!important;border:none!important;
  padding:0!important;border-radius:0!important;box-shadow:none!important;}
.panel_card > .styler{background:var(--is-card)!important;border:none!important;
  padding:8px 0!important;}
.panel_card .panel_card > .styler{background:transparent!important;padding:0!important;}
.panel_card .sec_title{margin:0 0 8px!important;}
.panel_card .sec_note{margin:0!important;}

/* ===== 资产浏览视图切换（组件始终挂载，仅靠容器 class 控制显隐，避免动态卸载崩溃）===== */
/* 默认：两个浏览视图隐藏，主 Tabs 显示 */
#view_switcher > #style_browser_view,
#view_switcher > #elem_browser_view{display:none;}
/* 风格浏览态：隐藏主 Tabs，风格视图按 flex 显示 */
#view_switcher.show-style > #main_tabs{display:none;}
#view_switcher.show-style > #style_browser_view{display:flex;}
/* 元素角色浏览态 */
#view_switcher.show-elem > #main_tabs{display:none;}
#view_switcher.show-elem > #elem_browser_view{display:flex;}
/* 浏览 Group 去掉 Soft 默认灰底，内部 .styler 统一为奶油卡片 */
#style_browser_view,#elem_browser_view{background:transparent!important;border:none!important;box-shadow:none!important;}
#style_browser_view .styler,#elem_browser_view .styler{background:var(--is-card)!important;border:1px solid var(--is-line)!important;border-radius:var(--is-radius)!important;}

/* ===== v54 D2：下拉弹层统一（圆角 / 阴影 / 行高 / hover / 选中 / 滚动 / 省略）===== */
div.options, ul.options{
  border:1px solid var(--is-line2)!important;
  border-radius:var(--is-radius)!important;
  box-shadow:var(--is-shadow)!important;
  max-height:320px!important;
  overflow-y:auto!important;
  padding:4px!important;
}
ul.options li, li.item{
  min-height:34px!important;
  line-height:22px!important;
  padding:6px 10px!important;
  border-radius:7px!important;
  white-space:nowrap!important;
  overflow:hidden!important;
  text-overflow:ellipsis!important;
  color:var(--is-ink)!important;
}
ul.options li:hover, li.item:hover{background:var(--is-inner)!important;}
ul.options li.selected, ul.options li[aria-selected="true"], li.item.selected{
  background:rgba(62,140,201,.12)!important;
  color:var(--is-accent)!important;
  font-weight:600!important;
}
ul.option-list{max-height:320px!important;overflow-y:auto!important;}

/* ===== v54 D3：折叠面板统一（标题行 / 间距 / 内层透明）===== */
.gr-accordion .label-wrap,
.accordion .label-wrap{
  min-height:44px!important;
  display:flex!important;
  align-items:center!important;
  color:var(--is-ink)!important;
}
.gr-accordion .label-wrap span,
.accordion .label-wrap span,
.accordion .label-wrap .label-text{font-weight:600!important;color:var(--is-ink)!important;}
.gr-accordion .content,
.accordion .content{padding-top:10px!important;}
.gr-accordion > .label-wrap + div{padding-top:10px!important;}
.gr-accordion .styler,
.accordion .styler,
.accordion .gr-group{background:transparent!important;border:none!important;box-shadow:none!important;}

/* ===== v54 D5：只读图空态（虚线边框 + 淡色占位图标）===== */
div.empty.large{
  border:1px dashed var(--is-line2)!important;
  border-radius:var(--is-radius)!important;
}
div.empty.large svg{color:var(--is-ink3)!important;}

/* ===== v55 E1：资产库详情大图限高、居中、不裁切 ===== */
.lib_detail_img{max-height:min(58vh,620px)!important;}
.lib_detail_img .image-container,.lib_detail_img [data-testid="image"]{
  max-height:min(58vh,620px)!important;background:var(--is-inner)!important;}
.lib_detail_img img{max-height:min(58vh,620px)!important;width:auto!important;
  max-width:100%!important;object-fit:contain!important;margin:0 auto!important;display:block!important;}

/* ===== v55 E3：上传区限高，避免占半屏 ===== */
.file_compact .file-preview,.file_compact .wrap,.file_compact .upload-container{
  min-height:110px!important;max-height:170px!important;overflow:auto!important;}
.file_compact .file-preview img{max-height:120px!important;width:auto!important;}

/* ===== v56 F1：总览网格按可用宽度自动列数，单张卡片不再被放大 ===== */
#style_browser_view .grid-container,#elem_browser_view .grid-container{
  grid-template-columns:repeat(auto-fill,minmax(200px,1fr))!important;
  grid-template-rows:none!important;
  grid-auto-rows:auto!important;
  align-content:start!important;
}
#style_browser_view .thumbnail-lg,#elem_browser_view .thumbnail-lg{
  aspect-ratio:1/1!important;height:auto!important;min-height:0!important;
}
#style_browser_view .thumbnail-lg img,#elem_browser_view .thumbnail-lg img{
  width:100%!important;height:100%!important;object-fit:contain!important;
}

/* ===== v57 F1：资产库高度随卡片数量自适应，最多 560 ===== */
.lib_gallery{height:auto!important;max-height:560px!important;}
.lib_gallery .grid-wrap{height:auto!important;max-height:560px!important;overflow:auto!important;}
.lib_gallery .gallery-container{height:auto!important;}
/* Gradio 会把 class 挂到外层容器，若外层仍固定 560，用 :has 兜底 */
#style_browser_view .block:has(.grid-wrap),#elem_browser_view .block:has(.grid-wrap){height:auto!important;}
#style_browser_view .styler:has(.grid-wrap),#elem_browser_view .styler:has(.grid-wrap){height:auto!important;}
#style_browser_view .gr-group:has(.grid-wrap),#elem_browser_view .gr-group:has(.grid-wrap){height:auto!important;}

/* ===== v57 F2：资产库空态 ===== */
.lib_empty{background:var(--is-inner)!important;border:1px dashed var(--is-line2)!important;
  border-radius:14px!important;padding:48px 24px!important;text-align:center!important;color:var(--is-ink2)!important;}
.lib_empty h3{font-size:16px!important;color:var(--is-ink)!important;margin:0 0 8px!important;font-weight:600!important;}
.lib_empty p{margin:0!important;font-size:13.5px!important;}

/* ===== v57 F4：Toast 暖色化 ===== */
.toast-body{
  background:var(--is-card)!important;
  border:1px solid var(--is-line)!important;
  border-left:4px solid var(--is-accent)!important;
  border-radius:14px!important;
  box-shadow:0 16px 34px rgba(90,72,40,.16)!important;
  padding:14px 16px!important;
}
.toast-body.warning{border-left-color:#C9832F!important;}
.toast-body.error{border-left-color:#C0563C!important;}
.toast-body.info{border-left-color:var(--is-accent)!important;}
/* 隐藏英文标题，保留图标与正文 */
.toast-title-row{display:none!important;}
.toast-close{margin-left:auto!important;color:var(--is-ink3)!important;}
.toast-text,.toast-detail,.toast-message{color:var(--is-ink)!important;font-size:13.5px!important;line-height:1.6!important;}
.toast-icon.warning{color:#C9832F!important;}
.toast-icon.error{color:#C0563C!important;}
.toast-icon.info{color:var(--is-accent)!important;}

/* ===== v58 G1：④成品左列配平（方案 A：四按钮纵排 + 状态框拉伸） ===== */
.final_ctrl{
  position:static!important;
  align-self:stretch!important;
  display:flex!important;
  flex-direction:column!important;
}
.final_btns{display:flex!important;flex-direction:column!important;gap:8px!important;}
.final_btns button.lg:not(.module-nav):not(.sidebar-nav){width:100%!important;flex:0 0 auto!important;
  white-space:nowrap!important;}
.final_status{flex:1 1 auto!important;min-height:160px!important;display:flex!important;
  flex-direction:column!important;}
.final_status textarea{height:100%!important;min-height:140px!important;}

/* ===== v58 G2 / v59 H2：我的风格创作两行内容底边配平 ===== */
.style_create_row,.style_child_row{align-items:stretch!important;}
.style_ref_col,.child_ref_col{display:flex!important;flex-direction:column!important;}
.style_ref_col > .form:last-child{flex:1 1 auto!important;display:flex!important;flex-direction:column!important;
  min-height:0!important;}
.style_ref_col > .form:last-child > .block{flex:1 1 auto!important;display:flex!important;
  flex-direction:column!important;min-height:0!important;}
.style_ref_col > .form:last-child textarea{height:100%!important;min-height:82px!important;}
.child_ref_col > .form:last-child{margin-top:auto!important;}

/* ===== v59 H1：④成品右列预览块撑满 ===== */
.final_preview_col{display:flex!important;flex-direction:column!important;align-self:stretch!important;}
.final_preview_col > .block{flex:1 1 auto!important;display:flex!important;flex-direction:column!important;
  min-height:0!important;}
.final_preview_col .image-container{height:100%!important;min-height:0!important;}

/* ===== v58 G3：Toast 图标与首行文字同行 ===== */
.toast-body{display:grid!important;grid-template-columns:auto 1fr auto!important;
  align-items:start!important;column-gap:2px!important;row-gap:6px!important;}
.toast-body .toast-header{display:contents!important;}
.toast-body .toast-icon{grid-column:1!important;grid-row:1!important;margin-top:-7px!important;}
.toast-body .toast-messages{grid-column:2!important;grid-row:1!important;min-width:0!important;
  padding-left:0!important;margin-left:0!important;}
.toast-body .toast-message-item{padding-left:0!important;margin-left:0!important;}
.toast-body .toast-close{grid-column:3!important;grid-row:1!important;margin-left:0!important;}
.toast-body .timer{grid-column:1/4!important;grid-row:2!important;}

/* ===== v58 G4：按钮文案不换行 ===== */
.final_card button{white-space:nowrap!important;}

/* ===== v60 H1：③合成元素缩略图空态 ===== */
.elem_thumb_empty{max-height:180px!important;overflow:hidden!important;margin:0!important;}

/* ===== v61 I1：作品库视图与网格（复用 lib_gallery / lib_empty / lib_detail_img） ===== */
#view_switcher > #works_view{display:none;}
#view_switcher.show-works > #main_tabs{display:none;}
#view_switcher.show-works > #works_view{display:flex;}
#works_view{background:transparent!important;border:none!important;box-shadow:none!important;}
#works_view .styler{background:var(--is-card)!important;border:1px solid var(--is-line)!important;
  border-radius:var(--is-radius)!important;}
#works_view .grid-container{
  grid-template-columns:repeat(auto-fill,minmax(200px,1fr))!important;
  grid-template-rows:none!important;grid-auto-rows:auto!important;align-content:start!important;
}
#works_view .thumbnail-lg{aspect-ratio:1/1!important;height:auto!important;min-height:0!important;}
#works_view .thumbnail-lg img{width:100%!important;height:100%!important;object-fit:contain!important;}
#works_view .block:has(.grid-wrap),#works_view .styler:has(.grid-wrap),#works_view .gr-group:has(.grid-wrap){
  height:auto!important;
}

/* ===== v62 J2：风格详情参考图缩略图（96×96 × 最多 3 张） ===== */
#style_browser_view .style_refs_gallery{max-height:110px!important;overflow:hidden!important;}
#style_browser_view .style_refs_gallery .grid-container{
  grid-template-columns:repeat(3,96px)!important;
  grid-template-rows:96px!important;
  justify-content:start!important;
  gap:8px!important;
}
#style_browser_view .style_refs_gallery .thumbnail-lg{
  width:96px!important;height:96px!important;aspect-ratio:1/1!important;min-height:0!important;
}
#style_browser_view .style_refs_gallery .thumbnail-lg img{
  width:100%!important;height:100%!important;object-fit:cover!important;
}

/* ===== v62 J3：作品库空态只保留内层虚线卡 ===== */
#works_view .gr-group:has(.lib_empty){
  border:none!important;box-shadow:none!important;background:transparent!important;padding:0!important;
}

/* ===== v63 K2：元素梗说明自然换行，不撑破卡片 ===== */
#elem_browser_view .sec_note{
  max-width:100%!important;overflow-wrap:anywhere!important;word-break:break-word!important;
  white-space:pre-wrap!important;line-height:1.7!important;
}

/* ===== v65 M2：参考图上传区收口（保留拖拽提示，高度约 110–130） ===== */
#style_browser_view .style_ref_files{height:126px!important;max-height:130px!important;overflow:hidden!important;}
#style_browser_view .style_ref_files .wrap,
#style_browser_view .style_ref_files .upload-container,
#style_browser_view .style_ref_files .file-preview{min-height:104px!important;max-height:118px!important;overflow:auto!important;}

/* ===== v69 Q1：详情来源收成标题行紧凑徽标 ===== */
#elem_browser_view .elem_detail_head{flex-wrap:nowrap!important;overflow:hidden!important;}
#elem_browser_view .elem_detail_head .sec_title{
  flex:1 1 auto!important;flex-basis:0!important;min-width:0!important;white-space:nowrap!important;
  overflow:hidden!important;text-overflow:ellipsis!important;
}
#elem_browser_view .elem_detail_head button{flex:0 0 auto!important;}
#elem_browser_view .elem_detail_head .sec_note{
  flex:0 1 auto!important;width:auto!important;max-width:340px!important;min-width:0!important;
  flex-basis:max-content!important;
  margin:0!important;padding:4px 10px!important;
  background:var(--is-inner)!important;border:1px solid var(--is-line)!important;
  border-radius:999px!important;box-shadow:none!important;
  white-space:nowrap!important;overflow:hidden!important;text-overflow:ellipsis!important;
}
#elem_browser_view .elem_detail_head .sec_note p{
  margin:0!important;font-size:12px!important;line-height:1.4!important;
  white-space:nowrap!important;overflow:hidden!important;text-overflow:ellipsis!important;
  color:var(--is-ink2)!important;
}
#elem_browser_view .elem_jump_row{
  flex-wrap:nowrap!important;gap:8px!important;align-items:center!important;
}
#elem_browser_view .elem_jump_row > .block:first-child{
  flex:1 1 auto!important;min-width:0!important;
}
#elem_browser_view .elem_jump_row textarea{min-height:38px!important;}
#elem_browser_view .elem_tools_row{
  gap:8px!important;align-items:center!important;flex-wrap:wrap!important;
  margin-top:0!important;padding:0!important;
}
#elem_browser_view .elem_tools_row .sec_note{
  flex:0 0 auto!important;width:auto!important;margin:0!important;padding:0!important;
  background:none!important;border:none!important;white-space:nowrap!important;
}
#elem_browser_view .elem_tools_row fieldset{
  min-width:max-content!important;width:auto!important;flex:0 0 auto!important;
  overflow:visible!important;padding:2px 4px!important;
  background:var(--is-inner)!important;
}
#elem_browser_view .elem_tools_row fieldset .wrap{
  display:flex!important;flex-direction:row!important;flex-wrap:nowrap!important;
  align-items:center!important;gap:2px!important;width:auto!important;
}
#elem_browser_view .elem_tools_row fieldset label{
  padding:4px 8px!important;white-space:nowrap!important;
}
#elem_browser_view #elem_source_dd{
  flex:0 0 150px!important;width:150px!important;min-width:0!important;
}
@media (max-width:1100px){
  #elem_browser_view .elem_jump_row{flex-wrap:wrap!important;}
  #elem_browser_view .elem_jump_row > .block:first-child{flex:1 1 100%!important;}
}
#view_switcher .style_sample_box{
  gap:0!important;margin:-12px 0 0!important;padding:0!important;
}
#view_switcher .sample_hint{
  margin:0!important;padding:0!important;line-height:18px!important;
}
#view_switcher .sample_hint p{
  margin:0!important;
}
#view_switcher .style_sample_gallery{
  margin:0!important;padding:0!important;
  background:transparent!important;border:none!important;box-shadow:none!important;
}
#view_switcher .style_sample_gallery .grid-container{
  gap:6px!important;
}
#view_switcher .style_sample_gallery .thumbnail-lg{
  height:92px!important;border-radius:10px!important;
}
#view_switcher .style_sample_gallery .icon-button-wrapper,
#view_switcher .style_sample_gallery .delete-button,
#view_switcher .style_sample_gallery .upload-container{
  display:none!important;
}
#view_switcher .style_sample_note{
  margin:0!important;padding:0!important;line-height:16px!important;
  font-size:12px!important;background:none!important;border:none!important;
}
#view_switcher .style_sample_note p{
  margin:0!important;
}
#view_switcher .style_compare_acc{
  margin-top:-9px!important;padding:0!important;
}
#view_switcher .style_compare_acc .label-wrap{
  margin-bottom:0!important;padding-top:6px!important;padding-bottom:6px!important;
  min-height:0!important;
}
#view_switcher .style_compare_row{
  gap:10px;
  justify-content:center!important;
}
@media (min-width:900px){
  #view_switcher .style_compare_img{
    max-width:240px!important;
  }
}
#view_switcher .style_compare_img img{
  object-fit:contain;
}
/* 隐藏 Gradio 原生页脚（Runs / 通过 API 使用 / 设置），避免从页面底部露出来 */
footer{display:none!important}
"""

# —— A4-1：Agent 两栏（对话 + 参数抽屉）——
# —— A4-3：创作助手视觉重构（三段式：header 56 / 对话流 flex / 输入行 auto）——
# —— A4-4：左侧「创作记忆」栏 ——
# —— v82：创作助手即首页（主区第一个 Tab 的内嵌面板；旧入口 / 遮罩 / ⤢ ✕ 全部删掉）——
CUSTOM_CSS += AGENT_CSS + """
/* v82：内嵌面板（不再 fixed 定位、不再遮罩、没有开合动画） */
/* 顶层的 js_on_load 挂载点不占版面（否则 Tab 上方会留一条 22px 白条） */
#agent_js_boot{display:none!important}
#agent_desk{position:relative!important;
  left:auto!important;right:auto!important;top:auto!important;bottom:auto!important;
  width:auto!important;height:calc(100vh - 32px)!important;min-height:560px!important;
  transform:none!important;z-index:auto;display:flex!important;
  flex-direction:column!important;overflow:hidden;background:#fff!important;padding:0;
  border-radius:20px!important;
  box-shadow:0 8px 30px rgba(23,52,80,.08),0 0 0 1px rgba(226,236,246,.9)!important;
  animation:none!important}
@media (max-width:900px){
  #agent_desk{height:calc(100vh - 24px)!important;min-height:0!important;border-radius:14px!important}
}
#agent_desk > .styler,#agent_desk > #agent_desk > .styler{display:flex!important;
  flex-direction:column!important;flex:1 1 auto!important;min-height:0!important;gap:0!important;
  background:#fff!important}
/* v82：头部品牌（28×28 ✦ 方徽 + 名称 + 英文副标；右侧真实/演练模式 + ⚙） */
.ag-brand{display:flex;align-items:center;gap:9px}
.ag-brand-mark{width:28px;height:28px;border-radius:9px;display:flex;align-items:center;
  justify-content:center;background:linear-gradient(135deg,#3E8CC9,#43A8BE);color:#fff;
  font-size:14px;box-shadow:0 4px 10px rgba(62,140,201,.26)}
.ag-brand-name{font-size:15px;font-weight:600;color:#1f3a52;white-space:nowrap}
.ag-brand-sub{font-size:11px;color:#9ab1c4;margin-left:2px;letter-spacing:.02em;
  white-space:nowrap}
#agent_desk_bar{flex:0 0 56px!important;min-height:56px!important;max-height:56px!important;
  display:flex!important;align-items:center!important;gap:6px!important;margin:0!important;
  padding:0 12px 0 18px!important;background:#fff!important;
  border-bottom:1px solid #edf3f9!important;flex-wrap:nowrap!important;
  position:relative!important;z-index:1700!important}
#agent_desk_bar > *{flex:0 0 auto!important}
#agent_desk_bar > .agent_desk_title{flex:1 1 auto!important;min-width:0!important}
#agent_desk_bar .agent_desk_title p,#agent_desk_bar .agent_desk_title .prose{margin:0!important;
  font-size:15px!important;font-weight:600!important;color:#1f3a52!important;line-height:1.4!important}
#agent_params_toggle,#agent_params_close{width:32px!important;min-width:32px!important;
  max-width:32px!important;height:32px!important;padding:0!important;border-radius:50%!important;
  background:transparent!important;color:#7189a0!important;border:none!important;
  box-shadow:none!important;font-size:15px!important;line-height:1!important}
#agent_params_toggle:hover,#agent_params_close:hover{background:#eef6fc!important;
  color:#3E8CC9!important}
/* A4-3：清掉 Gradio 默认卡片描边（#agent_params 内部再单独还原） */
#agent_desk .block{border:none!important;box-shadow:none!important;background:transparent!important;
  padding:0!important}
#agent_desk .form{border:none!important;box-shadow:none!important;background:transparent!important}
#agent_desk label{font-size:13px;color:#5b7186;font-weight:500}
#agent_desk .prose{color:#24384a}
/* A4-3：参数面板 = 右侧抽屉（fixed 不占对话列宽度，默认关闭） */
/* A4-4：抽屉改成相对容器的 absolute，跟着圆角一起被裁 */
#agent_desk #agent_params{position:absolute!important;right:0!important;top:0!important;bottom:0!important;
  width:380px!important;z-index:1600!important;background:#fff!important;
  box-shadow:-16px 0 40px rgba(31,78,121,.10)!important;padding:62px 18px 20px!important;
  overflow-y:auto!important;border-left:1px solid #eaf2f9!important;
  flex-wrap:nowrap!important;align-content:flex-start!important}
@media (max-width:748px){#agent_desk #agent_params{width:100%!important;padding-top:56px!important}}
#agent_desk #agent_params_head{flex-wrap:nowrap!important;align-items:center!important;
  gap:8px!important;margin-bottom:2px!important}
#agent_desk #agent_params_head > .block{flex:1 1 auto!important;min-width:0!important}
/* 抽屉只有 380px：抽屉里的两栏表单改成上下堆叠 */
#agent_desk #agent_params_body{flex-direction:column!important;align-items:stretch!important;
  flex-wrap:nowrap!important}
#agent_desk #agent_params_body > .column{width:100%!important;min-width:0!important;
  flex:1 1 auto!important}
#agent_desk #agent_clear{flex:0 0 auto!important;width:auto!important;min-width:0!important;
  font-size:12px!important;padding:4px 10px!important}
#agent_desk #agent_params .block{border:1px solid #eef4fa!important;background:#fff!important;
  border-radius:10px!important;padding:8px 10px!important;box-shadow:none!important}
"""

# v83-1：创作助手独立门户 —— 助手首页隐藏全局侧栏、主区铺满；手动页/资产库保留悬浮球
CUSTOM_CSS += """
/* 助手首页（view_switcher.show-agent）：全局侧栏整体移出屏幕
   注意：不能用 display:none —— Gradio 靠侧栏实测宽度算 .wrap 的 padding-left，
   一旦量到 0，回到手动页就少一块留白、内容压到侧栏底下 */
body:has(#view_switcher.show-agent) .sidebar,
body:has(#view_switcher.show-agent) .gradio-sidebar{transform:translateX(-100%)!important;
  visibility:hidden!important;pointer-events:none!important}
body:has(#view_switcher.show-agent) .wrap.sidebar-parent{padding-left:0!important}
/* 侧栏没了以后让主区真正吃满（去掉 Gradio 外层 1280px 上限与左右内边距） */
body:has(#view_switcher.show-agent) .main.fillable{max-width:100%!important;
  padding:12px 16px!important}
body:has(#view_switcher.show-agent) #view_switcher{flex:1 1 100%!important;
  width:100%!important;max-width:100%!important;min-width:0!important}
body:has(#view_switcher.show-agent) #agent_desk{width:100%!important;max-width:none!important}
/* 顶栏「🛠 手动调试」：与模式按钮同款细描边 pill，不抢视觉中心 */
#agent_manual{width:auto!important;min-width:0!important;height:30px!important;
  min-height:30px!important;padding:0 12px!important;border-radius:999px!important;
  font-size:12px!important;font-weight:600!important;background:#fff!important;
  color:#35709c!important;border:1px solid #dbeafa!important;box-shadow:none!important}
#agent_manual:hover{background:#eef6fc!important;border-color:#b9d7ee!important}
/* 右下角悬浮球（v83-3 起：点它开/关悬浮助手小窗）；助手首页隐藏 */
#agent_float{position:fixed!important;right:22px!important;bottom:22px!important;
  z-index:1200!important;width:auto!important;min-width:0!important;height:40px!important;
  min-height:40px!important;border-radius:999px!important;padding:0 18px!important;
  background:linear-gradient(135deg,#2F7FB8,#3FA7D6)!important;color:#fff!important;
  border:0!important;font-size:13px!important;font-weight:600!important;
  box-shadow:0 6px 18px rgba(47,127,184,.35)!important}
#agent_float:hover{filter:brightness(1.05);box-shadow:0 10px 24px rgba(47,127,184,.42)!important}
body:has(#view_switcher.show-agent) #agent_float{display:none!important}
/* 手动页底部给悬浮球留白，别挡住主按钮 */
body:has(#view_switcher:not(.show-agent)) #main_tabs{padding-bottom:56px!important}
/* v83-3（131 号）：悬浮助手小窗（收起由 Gradio 的行内 display 控制，这里别写 !important 的 display） */
#agent_float_panel{position:fixed!important;right:22px!important;bottom:74px!important;
  z-index:1201!important;width:348px!important;background:#fff!important;
  border:1px solid #dbe9f5!important;border-radius:16px!important;padding:12px 14px!important;
  box-shadow:0 12px 34px rgba(31,86,130,.18)!important;gap:8px!important}
body:has(#view_switcher.show-agent) #agent_float_panel{display:none!important}
#agent_float_head{gap:6px!important;align-items:center!important;flex-wrap:nowrap!important}
#agent_float_head > *{min-width:0!important}
#agent_float_head .prose p{margin:0!important;font-size:13px!important;font-weight:600!important;
  color:#1f3a52!important;white-space:nowrap!important;overflow:hidden!important;
  text-overflow:ellipsis!important}
#agent_float_close{flex:0 0 auto!important;width:26px!important;height:26px!important;
  min-width:26px!important;min-height:26px!important}
#agent_float_body{gap:6px!important;flex-wrap:nowrap!important;align-items:center!important}
#agent_float_body > *:first-child{flex:1 1 auto!important;min-width:0!important}
#agent_float_in{min-width:0!important}
#agent_float_in textarea{font-size:12.5px!important;height:34px!important;
  min-height:34px!important;padding:6px 8px!important;line-height:18px!important}
#agent_float_send{flex:0 0 auto!important;min-width:0!important;padding:6px 12px!important;
  height:34px!important;min-height:34px!important;border-radius:10px!important;
  font-size:12.5px!important;white-space:nowrap!important}
#agent_float_home{width:100%!important;font-size:12px!important;height:28px!important;
  min-height:28px!important;padding:0 10px!important;border-radius:9px!important;
  background:#f7fbfe!important;border:1px solid #dbeafa!important;color:#35709c!important}
@media (max-width:700px){
  #agent_float{right:12px!important;bottom:12px!important;height:34px!important;
    min-height:34px!important;padding:0 12px!important;font-size:12px!important}
  #agent_float_panel{right:10px!important;left:10px!important;width:auto!important;
    bottom:62px!important}
}
"""

# A4-1-fix：多行 textarea 里 Enter 默认只换行，submit 事件收不到，这里手动转成「点发送」
CHAT_ENTER_JS = """
(function(){
  if (window.__studioChatEnter) return;
  window.__studioChatEnter = true;
  // A4-4-fix：Gradio 6 的 textarea 在 lines=1/max_lines=4 时 Enter 只换行、不派发 submit，
  // 这里兜底：纯 Enter → 点同一个 #agent_send（不复制业务逻辑）；Shift+Enter 换行；
  // 输入法组合中（isComposing / keyCode 229）按 Enter 只确认候选词。
  document.addEventListener('keydown', function(e){
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
    var t = e.target;
    if (!t || t.tagName !== 'TEXTAREA' || !t.closest || !t.closest('#agent_chat_in')) return;
    e.preventDefault();
    var all = document.querySelectorAll('#agent_send');
    var btn = all.length ? all[all.length - 1] : null;
    if (btn && !btn.disabled) btn.click();
  }, true);

  // v82：创作助手是首页内嵌面板 —— 不再有「点外面关闭 / ⤢ 铺满 / 每次打开聚焦」
  // 只在输入框第一次出现时聚焦一次，方便直接打字
  window.__studioChatFocused = false;
  var focusChat = function(){
    if (window.__studioChatFocused) return;
    var boxes = document.querySelectorAll('#agent_chat_in textarea');
    if (boxes.length) {
      window.__studioChatFocused = true;
      boxes[boxes.length - 1].focus();
    }
  };
  new MutationObserver(focusChat).observe(document.body, {childList: true, subtree: true});
  setTimeout(focusChat, 800);
})();
"""

THEME = gr.themes.Soft(primary_hue="blue", secondary_hue="cyan").set(
    body_background_fill="#F7F4EE",
    body_text_color="#2E3A44",
    body_text_color_subdued="#7A8794",
    block_background_fill="#FFFFFF",
    block_border_color="#E8E2D6",
    block_label_text_color="#7A8794",
    block_title_text_color="#2E3A44",
    block_shadow="0 12px 26px rgba(90,72,40,.08)",
    input_background_fill="#FCFAF5",
    input_border_color="#E8E2D6",
    input_placeholder_color="#A8A294",
    border_color_accent="#3E8CC9",
    color_accent="#3E8CC9",
    color_accent_soft="rgba(62,140,201,.14)",
    button_primary_background_fill="#3E8CC9",
    button_primary_text_color="#ffffff",
    button_secondary_background_fill="#FFFFFF",
    button_secondary_text_color="#3E8CC9",
    button_secondary_border_color="#D9D1C2",
    button_small_text_size="14px",
)

# v35：侧栏模块导航与主区 Tab 的高亮同步（MutationObserver 监听 aria-selected）
# Gradio 6 不执行 gr.HTML 内联 <script>，改用 js_on_load 挂载本段代码
NAV_SYNC_JS = """
(function(){
  function sync(){
    // 按模块名精确匹配，避免命中创作工坊内部子步骤的 role=tab
    var pairs=[['创作助手','nav-agent'],['智能调色','nav-color'],['风格渲染','nav-style'],['创作工坊','nav-studio']];
    var active=null;
    document.querySelectorAll('#main_tabs [role=tab][aria-selected="true"]').forEach(function(t){
      var txt=(t.textContent||'').trim();
      pairs.forEach(function(p){ if(txt===p[0]) active=p[1]; });
    });
    document.querySelectorAll('.module-nav').forEach(function(n){
      n.classList.toggle('active', active!==null && n.classList.contains(active));
    });
  }
  function boot(){
    var root=document.querySelector('#main_tabs');
    if(root && !root.__navObserved){
      root.__navObserved=true;
      new MutationObserver(sync).observe(root,{
        subtree:true, attributes:true, attributeFilter:['aria-selected']
      });
    }
    sync();
  }
  boot();
  setTimeout(boot,300);
  setTimeout(boot,1000);
  setTimeout(boot,2500);
})();
"""

# 浏览视图通过外部 CSS 切换显隐时，Gallery 的 lazy img 不会自动触发加载，
# 这里监听 view_switcher 的 class，一旦进入浏览态就强制把内部图片改为 eager 并重载。
BROWSER_FIX_JS = """
(function(){
  function forceLoad(root){
    root.querySelectorAll('img[loading="lazy"]').forEach(function(img){
      img.loading = 'eager';
      var s = img.src;
      img.removeAttribute('src');
      img.setAttribute('src', s);
    });
  }
  function watch(){
    var root = document.getElementById('view_switcher');
    if(!root || root.__browserFixObserved) return;
    root.__browserFixObserved = true;
    new MutationObserver(function(){
      var cls = root.className || '';
      if(cls.indexOf('show-style') >= 0 || cls.indexOf('show-elem') >= 0 || cls.indexOf('show-works') >= 0){
        setTimeout(function(){ forceLoad(root); }, 80);
      }
    }).observe(root, {attributes:true, attributeFilter:['class']});
  }
  watch();
  setTimeout(watch, 300);
  setTimeout(watch, 1000);
})();
"""

# ===== 103：头像回调（只动头像 / 弹层，不碰任何业务状态） =====

def _avatar_pick(src):
    """从 Gallery / 上传控件的返回值里取图片路径。

    兼容（实测 Gradio 6.32）：str / FileData({path,...}) /
    gallery.select 的 evt.value = {"image": {path, url, ...}, "caption": ...} /
    (path, caption) / [(path, caption)]。
    """
    value = src
    for _ in range(4):
        if isinstance(value, (list, tuple)):
            if not value:
                return None
            value = value[0]
        elif isinstance(value, dict):
            if value.get("path"):
                value = value["path"]
                break
            nxt = value.get("image") or value.get("file")
            if nxt is None:
                return None
            value = nxt
        elif value is not None and not isinstance(value, str) and hasattr(value, "path"):
            value = getattr(value, "path", "") or ""
            break
        else:
            break
    return value or None


def _avatar_select(evt: gr.SelectData):
    """103-fix：点选作品库缩略图 → 记下选中的那张。

    验收发现：Gallery 当普通按钮的输入时，拿到的是整份列表（`_avatar_pick` 只会取第一张），
    不是用户点的那张——所以改成用 gallery.select 事件把选中项存进 avatar_pick 状态。
    返回 (选中路径, 提示文字)，outputs=[avatar_pick, avatar_msg]。
    """
    picked = _avatar_pick(getattr(evt, "value", None))
    if not picked:
        return "", ""
    return str(picked), f"已选：{Path(str(picked)).name}"


def _avatar_apply(src):
    """outputs：[avatar_img, avatar_state, avatar_dialog, avatar_msg, avatar_pick]（5 个）。"""
    picked = _avatar_pick(src)
    if not picked:
        gr.Warning("⚠️ 请先上传一张图，或点选一张作品")
        return gr.update(), gr.update(), gr.update(), "⚠️ 请先上传一张图，或点选一张作品", gr.update()
    rel = avatar_mod.save_avatar_image(picked, base_dir=BASE_DIR)
    if not rel:
        gr.Warning("⚠️ 图片无法读取或超过 8MB")
        return (
            gr.update(), gr.update(), gr.update(),
            "⚠️ 图片无法读取或超过 8MB（单张上限 8MB）", gr.update(),
        )
    gr.Info("头像已更换")
    return gr.update(value=rel), rel, gr.update(visible=False), "", ""


def _avatar_reset():
    # BrowserState 不落库空串（Gradio 把 "" 当默认值不写），所以写一个哨兵；解析时找不到文件自然回默认图
    return gr.update(value=DEFAULT_AVATAR_REL), "default", gr.update(visible=False), "", ""


def _avatar_restore(saved):
    return gr.update(value=resolve_avatar_path(saved, base_dir=BASE_DIR))


with gr.Blocks(title="Image Studio") as app:

    # ============================================================
    # 全局布局：左 Sidebar + 右主区域
    # ============================================================
    with gr.Row():
        with gr.Sidebar(width=260, open=True, position="left"):
            # 头像区：默认手绘带翅膀蛋挞；点圆形头像弹「更换头像」浮层（不参与任何业务回调）
            with gr.Column(elem_classes=["avatar-wrap"], min_width=0):
                avatar_img = gr.Image(
                    value=resolve_avatar_path(None, base_dir=BASE_DIR),
                    type="filepath",
                    show_label=False,
                    interactive=False,
                    elem_classes=["avatar-box"],
                    height=96,
                )
                avatar_hit = gr.Button("", elem_id="avatar_hit")
            gr.Markdown(
                '<div class="avatar-name">Image Studio</div>'
                '<div class="avatar-sub">本地图片工作台</div>'
            )

            # v82：创作助手排第一并默认高亮；原三大模块收进「手动微调 · 高级模式」
            gr.Markdown("**创作**", elem_classes=["sidebar-section-title"])
            nav_agent_btn = gr.Button(
                "创作助手", elem_classes=["module-nav", "nav-agent", "active"]
            )
            gr.Markdown(
                "手动微调 · 高级模式",
                elem_classes=["sidebar-section-title", "sidebar-adv-title"],
            )
            nav_color_btn = gr.Button("智能调色", elem_classes=["module-nav", "nav-color"])
            nav_render_btn = gr.Button(
                "风格渲染", elem_classes=["module-nav", "nav-style"]
            )
            nav_studio_btn = gr.Button(
                "创作工坊", elem_classes=["module-nav", "nav-studio"]
            )

            # 资产分组
            gr.Markdown("**资产**", elem_classes=["sidebar-section-title"])
            nav_style_btn = gr.Button("🎨 风格库", elem_classes=["sidebar-nav"])
            nav_elem_btn = gr.Button("🎭 元素角色库", elem_classes=["sidebar-nav"])
            nav_works_btn = gr.Button("🖼 作品库", elem_classes=["sidebar-nav"])

            # 底部状态（只读）：计数在构建时直接写入，不再留 "-" 占位
            nav_style_n = len(style_lab.list_styles())
            nav_elem_n = len(elements.list_elements())
            gr.Markdown("---")
            gr.Markdown(
                f"""
                <div style="font-size:12px; color:#58748E; line-height:1.7;">
                当前模型：Seedream 4.0<br/>
                风格数：<span id="nav-style-count">{nav_style_n}</span><br/>
                元素数：<span id="nav-elem-count">{nav_elem_n}</span>
                </div>
                """.strip()
            )

            # 高亮同步脚本（js_on_load 在组件渲染时执行；Gradio 6 不执行内联 script）
            gr.HTML('<div style="display:none"></div>', js_on_load=NAV_SYNC_JS)
            gr.HTML('<div style="display:none"></div>', js_on_load=BROWSER_FIX_JS)

        # —— 主区域：创作助手即首页（v82），手动微调三大模块收在后面 ——
        with gr.Column(scale=8, elem_id="view_switcher", elem_classes=["show-agent"]) as view_switcher:
            # A4-4：创作记忆放在顶层 —— 面板在 Tab 里也要保证页面加载时能 hydration
            agent_memory = gr.BrowserState([], storage_key="studio_agent_memory_v1")
            gr.HTML(
                '<div style="display:none"></div>',
                js_on_load=CHAT_ENTER_JS,
                elem_id="agent_js_boot",
            )

            # v82-4：手动三 Tab 顶部的「高级模式」细条 + 一键回到创作助手
            def _adv_bar():
                with gr.Row(elem_classes=["adv-bar"]):
                    gr.Markdown(
                        "**手动微调 · 高级模式** —— 想省事就回创作助手，用说的"
                        "（右下角 ✦ 也能问一句）",
                        elem_classes=["adv-note"],
                        scale=1,
                    )
                    return gr.Button(
                        "← 回到创作助手", size="sm",
                        elem_classes=["back-to-agent"], scale=0,
                    )

            with gr.Tabs(elem_id="main_tabs", selected="agent") as main_tabs:

                # ============================================================
                # Tab 0（v82 首页）：创作助手 —— 内嵌面板，打开即用，不再是浮层
                # ============================================================
                with gr.Tab("创作助手", id="agent"):
                    with gr.Group(elem_id="agent_desk") as agent_desk:
                        with gr.Row(elem_id="agent_desk_bar", elem_classes=["agent_desk_bar"]):
                            gr.Markdown(
                                "<div class='ag-brand'>"
                                "<span class='ag-brand-mark'>✦</span>"
                                "<span class='ag-brand-name'>创作助手</span>"
                                "<span class='ag-brand-sub'>Image Studio</span>"
                                "</div>",
                                scale=1,
                                elem_classes=["agent_desk_title"],
                            )
                            manual_btn = gr.Button(
                                "🛠 手动调试", scale=0,
                                elem_id="agent_manual", elem_classes=["ag-manual"],
                            )
                            agent_mode_btn = gr.Button(
                                mode_label(default_mock()), scale=0,
                                elem_id="agent_mode", elem_classes=["ag-mode"],
                            )
                            agent_params_toggle = gr.Button(
                                "⚙", scale=0, elem_classes=["agent_icon_btn"],
                                elem_id="agent_params_toggle",
                            )
                        _agent_panel = build_agent_tab(memory_store=agent_memory)
                        # v82-4：顶栏模式按钮 ⇄ 抽屉里的「演练模式」复选框（唯一真相源仍是 mock_check）
                        agent_mode_btn.click(
                            toggle_mode,
                            inputs=[_agent_panel["mock"]],
                            outputs=[_agent_panel["mock"], agent_mode_btn],
                        )
                        _agent_panel["mock"].change(
                            lambda flag: gr.update(value=mode_label(flag)),
                            inputs=[_agent_panel["mock"]],
                            outputs=[agent_mode_btn],
                        )

                # ============================================================
                # Tab 1：智能调色（沿用原有实现）
                # ============================================================
                with gr.Tab("智能调色", id="color"):
                    back_agent_color = _adv_bar()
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
                            with gr.Row():
                                ai_btn = gr.Button("🤖 一键 AI 自动调色", variant="secondary", scale=0)
                                save_btn = gr.Button("💾 保存图片", variant="secondary", scale=0)
                        with gr.Column():
                            out_img = gr.Image(type="pil", label="处理结果（只读）", interactive=False, height=420)
                            ai_diagnosis = gr.Textbox(label="🩺 AI 诊断", lines=3, interactive=False,
                                                     placeholder="点击「一键 AI 自动调色」后显示分析结果")
                            save_info = gr.Textbox(label="保存结果", placeholder="保存后显示",
                                                   interactive=False)

                # ============================================================
                # Tab 2：风格渲染（沿用原有实现）
                # ============================================================
                with gr.Tab("风格渲染", id="style"):
                    style_lab.ensure_lab()
                    style_list_init = style_lab.list_styles()
                    style_choices_init = [
                        (style_lab.indented_name(s), s["name"]) for s in style_list_init
                    ]
                    style_default_init = style_list_init[0]["name"] if style_list_init else None

                    back_agent_style = _adv_bar()
                    with gr.Row():
                        with gr.Column():
                            style_in_img = gr.Image(type="pil", label="上传图片")
                            with gr.Column(elem_classes=["style_sample_box"]):
                                gr.Markdown("**没图？点一张示例开始**", elem_classes=["sample_hint"])
                                style_sample_gallery = gr.Gallery(
                                    value=STYLE_SAMPLE_FILES,
                                    columns=3,
                                    height=96,
                                    object_fit="cover",
                                    allow_preview=False,
                                    interactive=False,
                                    show_label=False,
                                    elem_classes=["style_sample_gallery"],
                                )
                                gr.Markdown(
                                    "AI 生成示例，仅用于试玩；点选后填入上方上传框。",
                                    elem_classes=["sec_note", "style_sample_note"],
                                )
                            style_dropdown = gr.Dropdown(
                                choices=style_choices_init,
                                value=style_default_init,
                                label="选择风格",
                                info="内置与专属风格，缩进为子风格",
                            )
                            style_extra = gr.Textbox(label="补充描述（可选）", placeholder="例：让光线更暗一些，背景加些烟雾", lines=2)
                            style_use_refs = gr.Checkbox(label="使用风格参考样图（更贴画风）", value=True)
                            style_gen_btn = gr.Button("🎨 开始生成", variant="primary")
                        with gr.Column():
                            style_out_img = gr.Image(type="pil", label="风格化结果（只读）", interactive=False, height=420)
                            with gr.Accordion("🔍 原图 / 成品对比", open=True, visible=False,
                                              elem_classes=["style_compare_acc"]) as style_compare_acc:
                                with gr.Row(elem_classes=["style_compare_row"]):
                                    style_before_img = gr.Image(
                                        label="原图", type="pil", interactive=False, height=200,
                                        elem_classes=["style_compare_img"],
                                    )
                                    style_after_img = gr.Image(
                                        label="成品", type="pil", interactive=False, height=200,
                                        elem_classes=["style_compare_img"],
                                    )
                            style_status = gr.Textbox(label="状态", placeholder="待操作",
                                                      interactive=False)
                            with gr.Row():
                                style_send_btn = gr.Button("↩️ 送回调色", variant="secondary", scale=0)
                                style_save_btn = gr.Button("💾 保存图片", variant="secondary", scale=0)
                            style_save_info = gr.Textbox(label="保存结果", placeholder="保存后显示",
                                                         interactive=False)

                    # —— 我的风格创作 ——
                    with gr.Accordion("🎨 我的风格创作", open=False):
                        # 第一行：创建新风格（左输入+操作 / 右素材与 Prompt）
                        with gr.Row(elem_classes=["style_create_row"]):
                            with gr.Column(scale=2):
                                new_style_name = gr.Textbox(label="风格名称", placeholder="例：我的赛博霓虹风")
                                new_style_desc = gr.Textbox(label="风格定位 / 想法", lines=2,
                                                            placeholder="一句话：想做什么风格？")
                                new_style_hint = gr.Textbox(label="补充说明（可选）", lines=2,
                                                             placeholder="例：希望偏冷色调、线条明显、未来感")
                                with gr.Row():
                                    new_style_ai_btn = gr.Button("✨ AI 提炼并保存风格",
                                                                 variant="primary", scale=1)
                                    new_style_manual_btn = gr.Button("📝 仅用文字创建风格",
                                                                     variant="secondary", scale=1)
                            with gr.Column(scale=1, elem_classes=["style_ref_col"]):
                                new_style_refs = gr.File(
                                    label="参考图",
                                    file_count="multiple", file_types=["image"],
                                    elem_classes=["file_compact"],
                                )
                                gr.Markdown("可多选，1~N 张参考图", elem_classes=["sec_note"])
                                new_style_manual_prompt = gr.Textbox(label="风格 Prompt",
                                                                      lines=3,
                                                                      placeholder="80~150 字，描述画风特征")
                        new_style_status = gr.Textbox(label="状态", placeholder="待操作",
                                                      interactive=False)

                        # 第二行：子风格延展（左输入 / 右素材与操作）
                        with gr.Row(elem_classes=["style_child_row"]):
                            with gr.Column(scale=2):
                                child_parent_dropdown = gr.Dropdown(
                                    choices=[s["name"] for s in style_list_init],
                                    value=style_default_init,
                                    label="父风格",
                                )
                                child_name = gr.Textbox(label="子风格名称", placeholder="例：日系动漫·赛博霓虹")
                                child_variation = gr.Textbox(
                                    label="差异化描述",
                                    lines=3,
                                    placeholder="必填：说明与父风格的不同",
                                )
                                child_hint = gr.Textbox(label="补充说明（可选）", lines=2)
                            with gr.Column(scale=1, elem_classes=["child_ref_col"]):
                                child_refs = gr.File(
                                    label="参考图",
                                    file_count="multiple", file_types=["image"],
                                    elem_classes=["file_compact"],
                                )
                                gr.Markdown("可多选，1~N 张参考图", elem_classes=["sec_note"])
                                child_gen_btn = gr.Button("🎨✨ 生成子风格（系列）", variant="primary")
                                child_status = gr.Textbox(label="状态", placeholder="待操作",
                                                          interactive=False,
                                                          elem_classes=["child_status"])

                    # —— 结果反哺与养成 ——
                    with gr.Accordion("🔁 结果反哺 & 风格养成", open=False):
                        with gr.Row():
                            with gr.Column():
                                fb_target_dropdown = gr.Dropdown(
                                    choices=[s["name"] for s in style_list_init],
                                    value=style_default_init,
                                    label="目标风格",
                                    info="把当前结果反哺给这个风格",
                                )
                            with gr.Column():
                                fb_feedback_btn = gr.Button("📥 把当前结果加入参考图", variant="secondary")
                                fb_refine_btn = gr.Button("🪄 基于参考图重新提炼风格档案", variant="secondary")
                            with gr.Column():
                                fb_status = gr.Textbox(label="状态", placeholder="待操作",
                                                       interactive=False)

                # ============================================================
                # Tab 3：创作工坊（原「梗图工坊」重构为四步骤）
                # ============================================================
                with gr.Tab("创作工坊", id="studio"):
                    back_agent_studio = _adv_bar()
                    with gr.Tabs(elem_id="studio_steps") as studio_steps:

                        # —— ① 准备（起点：选已有主角 或 上传主角图 → 进入设计）——
                        with gr.Tab("① 准备", id="step_prepare"):
                            gr.Markdown("### 🚀 开始创作", elem_classes=["sec_page_title"])
                            gr.Markdown(
                                "选一个已有主角，或上传一张主角图保存为新角色，然后进入设计。",
                                elem_classes=["sec_note"],
                            )
                            with gr.Row():
                                # 左列：集中所有操作（选择已有 / 上传 / 命名 / 保存）
                                with gr.Column(scale=1):
                                    with gr.Group(elem_classes=["panel_card"]):
                                        gr.Markdown("#### 👤 主角", elem_classes=["sec_title"])
                                        meme_role = gr.Dropdown(
                                            choices=meme.list_characters(),
                                            value=meme.list_characters()[0] if meme.list_characters() else None,
                                            label="选择已有主角",
                                            interactive=True,
                                        )
                                        gr.Markdown("**没有合适的主角？上传定妆图，保存为新角色**",
                                                    elem_classes=["sec_note"])
                                        prepare_role_img = gr.Image(type="pil", label="上传主角图", height=240)
                                        prepare_role_name = gr.Textbox(
                                            label="角色名称", placeholder="例：BLG 上单 Bin",
                                        )
                                        # v53：保存为主角与状态已移到右栏预览下方
                                        # v53：状态框已移到右栏
                                # 右列：大定妆预览，作为视觉焦点
                                with gr.Column(scale=1):
                                    char_preview = gr.Image(
                                        type="pil", label="定妆预览（生成后显示）",
                                        height=480, interactive=False,
                                    )
                                    prepare_role_save_btn = gr.Button("💾 保存为主角", variant="secondary")
                                    prepare_status = gr.Textbox(label="状态", placeholder="待操作",
                                                                interactive=False)
                            # 底部：进入设计（主操作，占满一行）
                            prepare_indie_btn = gr.Button("▶️ 进入设计 →", variant="primary", size="lg")

                        # —— ② 设计（角色 / 场景 / 梗元素，沿用原有实现）——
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
                                            with gr.Group(elem_classes=["panel_card"]):
                                                rd_refs = gr.File(
                                                    label="参考图",
                                                    file_count="multiple", file_types=["image"],
                                                    elem_classes=["file_compact"],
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
                                                rd_ratio = gr.Dropdown(
                                                    choices=ROLE_RATIOS, value="1536x2048", label="画面比例"
                                                )
                                                rd_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                                                # 低频项：终版提示词与修改建议收进默认折叠面板
                                                with gr.Accordion("📝 查看 / 编辑提示词（高级）", open=False):
                                                    rd_prompt = gr.Textbox(
                                                        label="终版提示词（可手动编辑）",
                                                        lines=8, interactive=True,
                                                    )
                                                    with gr.Row():
                                                        rd_revise = gr.Textbox(
                                                            label="修改提示词",
                                                            placeholder="例：裙子改成深蓝色，去掉多余挂件",
                                                            lines=1, scale=3,
                                                        )
                                                        rd_revise_btn = gr.Button("应用修改", variant="secondary", scale=0)
                                                rd_gen_btn = gr.Button("🖼️ 生成角色定妆图", variant="primary", size="lg")
                                        with gr.Column(scale=3, elem_classes=["design-preview-col"]):
                                            rd_preview = gr.Image(
                                                type="pil", label="预览（生成后显示）",
                                                height=DESIGN_IMG_H, interactive=False,
                                            )
                                            rd_save_name = gr.Textbox(
                                                label="保存名称",
                                                placeholder="例：蓝粉格温",
                                            )
                                            with gr.Row():
                                                rd_save_btn = gr.Button("💾 保存为角色", variant="primary", scale=0)
                                                rd_apply_btn = gr.Button("✅ 采用为当前主角", variant="secondary", scale=0)
                                            rd_status = gr.Textbox(label="状态", placeholder="待操作",
                                                                   interactive=False)

                                # ===== 场景设计区 =====
                                with gr.Tab("② 场景设计", id="scene_design"):
                                    with gr.Row():
                                        with gr.Column(scale=2):
                                            with gr.Group(elem_classes=["panel_card"]):
                                                sd_refs = gr.File(
                                                    label="参考图",
                                                    file_count="multiple", file_types=["image"],
                                                    elem_classes=["file_compact"],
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
                                                sd_ratio = gr.Dropdown(
                                                    choices=SCENE_RATIOS, value="2048x1152", label="画面比例"
                                                )
                                                sd_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                                                # 低频项：终版提示词与修改建议收进默认折叠面板
                                                with gr.Accordion("📝 查看 / 编辑提示词（高级）", open=False):
                                                    sd_prompt = gr.Textbox(
                                                        label="终版提示词（可手动编辑）",
                                                        lines=8, interactive=True,
                                                    )
                                                    with gr.Row():
                                                        sd_revise = gr.Textbox(
                                                            label="修改提示词",
                                                            placeholder="例：把墙面换成深色，减少杂物",
                                                            lines=1, scale=3,
                                                        )
                                                        sd_revise_btn = gr.Button("应用修改", variant="secondary", scale=0)
                                                sd_gen_btn = gr.Button("🖼️ 生成背景场景图", variant="primary", size="lg")
                                        with gr.Column(scale=3, elem_classes=["design-preview-col"]):
                                            sd_preview = gr.Image(
                                                type="pil", label="预览（生成后显示）",
                                                height=DESIGN_IMG_H, interactive=False,
                                            )
                                            sd_save_name = gr.Textbox(
                                                label="保存名称",
                                                placeholder="例：BLG 训练室背景",
                                            )
                                            with gr.Row():
                                                sd_save_btn = gr.Button("💾 保存进元素库", variant="primary", scale=0)
                                                sd_apply_btn = gr.Button("✅ 采用为当前场景", variant="secondary", scale=0)
                                            sd_status = gr.Textbox(label="状态", placeholder="待操作",
                                                                   interactive=False)

                                # ===== 梗元素设计区 =====
                                with gr.Tab("③ 梗元素设计", id="elem_design"):
                                    with gr.Row():
                                        with gr.Column(scale=2):
                                            with gr.Group(elem_classes=["panel_card"]):
                                                ed_refs = gr.File(
                                                    label="参考图",
                                                    file_count="multiple", file_types=["image"],
                                                    elem_classes=["file_compact"],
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
                                                ed_ratio = gr.Dropdown(
                                                    choices=ELEM_RATIOS, value="2048x2048", label="画面比例"
                                                )
                                                ed_ai_prompt = gr.Button("✨ AI 写提示词（参考图可选）", variant="secondary")
                                                # 低频项：终版提示词与修改建议收进默认折叠面板
                                                with gr.Accordion("📝 查看 / 编辑提示词（高级）", open=False):
                                                    ed_prompt = gr.Textbox(
                                                        label="终版提示词（可手动编辑）",
                                                        lines=8, interactive=True,
                                                    )
                                                    with gr.Row():
                                                        ed_revise = gr.Textbox(
                                                            label="修改提示词",
                                                            placeholder="例：换成奶白色，耳朵小一点",
                                                            lines=1, scale=3,
                                                        )
                                                        ed_revise_btn = gr.Button("应用修改", variant="secondary", scale=0)
                                                ed_gen_btn = gr.Button("🖼️ 生成梗元素图", variant="primary", size="lg")
                                        with gr.Column(scale=3, elem_classes=["design-preview-col"]):
                                            ed_preview = gr.Image(
                                                type="pil", label="预览（生成后显示）",
                                                height=DESIGN_IMG_H, interactive=False,
                                            )
                                            ed_save_name = gr.Textbox(
                                                label="保存名称",
                                                placeholder="例：大飞鼠玩偶",
                                            )
                                            with gr.Row():
                                                ed_save_btn = gr.Button("💾 保存进元素库", variant="primary", scale=0)
                                                ed_apply_btn = gr.Button("✅ 采用此梗元素", variant="secondary", scale=0)
                                            ed_status = gr.Textbox(label="状态", placeholder="待操作",
                                                                   interactive=False)

                        # —— ③ 合成（沿用原有实现 + 蓝图 Accordion）——
                        with gr.Tab("③ 合成", id="step_compose"):
                            scene_state = gr.State(value={
                                "img": None,
                                "prompt": "",
                            })

                            with gr.Group(elem_classes=["compose_body"]):
                                with gr.Row(elem_classes=["compose_top"]):
                                    with gr.Column(elem_classes=["compose_style_col"]):
                                        meme_style = gr.Dropdown(
                                            choices=trending.get_available_styles() + [CUSTOM_STYLE_OPTION],
                                            value=trending.DEFAULT_STYLE,
                                            label="画面风格",
                                            interactive=True,
                                            elem_classes=["compose_style"],
                                        )
                                    with gr.Column(elem_classes=["compose_model_col"]):
                                        provider_dd = gr.Dropdown(
                                            choices=["qwen", "seedream"],
                                            value="qwen",
                                            label="出图模型",
                                            interactive=True,
                                        )
                                    with gr.Column(elem_classes=["compose_note_col"]):
                                        gr.Markdown(
                                            "💡 qwen 最多带 3 张参考图；需要更多参考可切 seedream（最多 14 张）。",
                                            elem_classes=["sec_note"],
                                        )
                                with gr.Group(visible=False) as custom_box:
                                    custom_brief = gr.Textbox(
                                        label="一句话描述你的画风", lines=2,
                                        placeholder="例：冷冷的高级赛博风，蓝紫霓虹，金属质感",
                                    )
                                    with gr.Row():
                                        custom_apply_btn = gr.Button("✨ 生成并采用", variant="secondary", scale=0)
                                        custom_status = gr.Textbox(label="状态", placeholder="待操作",
                                                                   interactive=False, scale=3)
                                with gr.Row(elem_classes=["compose_mid"]):
                                    with gr.Group(elem_classes=["compose_panel"]):
                                        gr.Markdown("#### 🏞️ 场景", elem_classes=["sec_title"])
                                        scene_preview = gr.Image(
                                            type="pil", label="场景预览（生成后显示）",
                                            height=200, interactive=False,
                                        )
                                        scene_prompt_display = gr.Textbox(
                                            label="场景提示词", lines=2, interactive=False,
                                            placeholder="从场景设计区点「✅ 采用为当前场景」后这里显示",
                                        )
                                    with gr.Group(elem_classes=["compose_panel"]):
                                        gr.Markdown("#### 🎭 梗元素", elem_classes=["sec_title"])
                                        elem_multiselect = gr.Dropdown(
                                            choices=[e["name"] for e in elements.list_elements()],
                                            value=[], multiselect=True,
                                            label="选择梗元素", interactive=True,
                                        )
                                        with gr.Group(elem_classes=["elem_thumb_wrap"]):
                                            elem_gallery = gr.Gallery(
                                                label="元素缩略图",
                                                columns=4, height=200, interactive=False,
                                                object_fit="contain", allow_preview=False,
                                                visible=False,
                                            )
                                            elem_thumb_empty = gr.Markdown(
                                                "### 🎭 还没有元素\n\n"
                                                "在「②设计 · ③梗元素设计」生成或选择元素后，缩略图会出现在这里。",
                                                elem_classes=["lib_empty", "elem_thumb_empty"],
                                                visible=True,
                                            )
                                meme_extra = gr.Textbox(
                                    label="补充设定（可选）",
                                    placeholder="例：主角表情愤怒，整体高饱和，画面右上角藏彩蛋",
                                    lines=2,
                                )

                                with gr.Row():
                                    total_prompt_gen_btn = gr.Button(
                                        "✨ 整体生成总提示词（多图多模态）",
                                        variant="primary", scale=1,
                                    )
                                    gr.Markdown(
                                        "💡 点一次即可：后端自动完成「结构化 + 强约束 + 润色」，"
                                        "生成可直接出图的提示词。",
                                        elem_classes=["sec_note"], scale=2,
                                    )
                                meme_status = gr.Textbox(
                                    show_label=False, placeholder="待操作",
                                    interactive=False,
                                )

                                # 总提示词默认隐藏，需要时在高级区展开查看/微调
                                with gr.Accordion("高级·查看/编辑提示词", open=False):
                                    meme_prompt_full = gr.Textbox(
                                        label="总提示词",
                                        info="可手动微调，以此为准",
                                        lines=5,
                                    )

                                expanded_style_state = gr.State("")

                        # —— ④ 成品（预览 → 对话迭代 → 定稿）——
                        with gr.Tab("④ 成品", id="step_final"):
                            with gr.Group(elem_classes=["final_card"]):
                                preview_state = gr.State({
                                    "prompt": "", "round": 0, "finalized": False, "has_preview": False,
                                })
                                with gr.Row():
                                    # 左：描述修改（占 3 份）
                                    with gr.Column(scale=3, min_width=340, elem_classes=["final_ctrl"]):
                                        gr.Markdown(
                                            "#### ✏️ 描述修改",
                                            elem_classes=["sec_title"],
                                        )
                                        revise_type = gr.Radio(
                                            ["改画面", "改字幕"], value="改画面",
                                            label="修改方式",
                                        )
                                        revise_text = gr.Textbox(
                                            label="用一句话描述要改什么", lines=3,
                                            placeholder="改画面：把小橘猫移到左下角｜改字幕：底部加一行「BLG 加油」",
                                        )
                                        with gr.Column(elem_classes=["final_btns"]):
                                            revise_btn = gr.Button("提交修改", variant="primary")
                                            finalize_btn = gr.Button("✅ 定稿为成品", variant="secondary")
                                            meme_save_btn = gr.Button("💾 保存图片")
                                            meme_send_btn = gr.Button("↩️ 送回调色")
                                        reopen_btn = gr.Button("↩️ 退回继续修改", visible=False)
                                        round_text = gr.Textbox(label="状态", placeholder="待操作",
                                                                interactive=False,
                                                                elem_classes=["final_status"])
                                        meme_save_info = gr.Textbox(label="保存结果", placeholder="保存后显示",
                                                                    interactive=False)

                                    # 右：预览（占 7 份）
                                    with gr.Column(scale=7, min_width=420, elem_classes=["final_preview_col"]):
                                        with gr.Row(elem_classes=["sec_head"]):
                                            gr.Markdown(
                                                "#### 🖼️ 预览",
                                                elem_classes=["sec_title"], scale=1,
                                            )
                                            preview_btn = gr.Button(
                                                "🎬 生成预览", variant="primary", scale=0,
                                            )
                                        preview_image = gr.Image(
                                            type="pil", label="定稿前预览（可反复修改）",
                                            height=560, interactive=False,
                                        )
                                        final_image = gr.Image(
                                            type="pil", label="成品（定稿后可保存）",
                                            height=560, interactive=False, visible=False,
                                        )

                # v82：对话即工作台 —— 创作助手是主区第一个 Tab（见上方 #agent_desk）

            # v83-1：手动页 / 资产库右下角悬浮球（点它开/关小窗；助手首页由 CSS 隐藏）
            agent_float = gr.Button(
                "✦ 创作助手", elem_id="agent_float", elem_classes=["ag-float"]
            )
            # v83-3（131 号）：悬浮小窗 —— 问一句带回助手 / 直接回助手
            with gr.Column(visible=False, elem_id="agent_float_panel") as agent_float_panel:
                with gr.Row(elem_id="agent_float_head"):
                    gr.Markdown("**✦ 创作助手** · 说一句我接手", scale=1)
                    float_close = gr.Button(
                        "✕", scale=0, elem_classes=["agent_icon_btn"],
                        elem_id="agent_float_close",
                    )
                with gr.Row(elem_id="agent_float_body"):
                    float_in = gr.Textbox(
                        show_label=False,
                        lines=1,
                        max_lines=2,
                        container=False,
                        placeholder="比如：把字幕改成… / 换 3:4 竖图",
                        elem_id="agent_float_in",
                    )
                    float_send = gr.Button(
                        "发过去 →", variant="primary", size="sm", scale=0,
                        elem_id="agent_float_send",
                    )
                float_home = gr.Button(
                    "回到创作助手", size="sm", elem_id="agent_float_home"
                )
            float_open = gr.State(False)

            # ============================================================
            # 资产库专属浏览视图（与 main_tabs 同级，默认 CSS 隐藏；侧栏资产按钮打开）
            # ============================================================
            with gr.Group(visible=True, elem_id="style_browser_view") as style_browser_view:
                with gr.Row(elem_classes=["lib_head"]):
                    style_browser_back = gr.Button("← 返回", variant="secondary", scale=0)
                    gr.Markdown("#### 🎨 风格库", elem_classes=["sec_title"], scale=1)
                    style_browser_apply = gr.Button("✅ 采用此风格", variant="primary", scale=0)
                with gr.Group(visible=True) as style_grid_wrap:
                    style_browser_gallery = gr.Gallery(
                        label="风格卡片",
                        columns=4, height=560, object_fit="contain",
                        allow_preview=False, show_label=False,
                        elem_classes=["lib_gallery"],
                    )
                    style_grid_empty = gr.Markdown(
                        "### 🗂 还没有风格素材\n\n在「风格渲染」里生成并保存风格，卡片会出现在这里。",
                        elem_classes=["lib_empty"], visible=False,
                    )
                with gr.Group(visible=False) as style_detail_wrap:
                    with gr.Row(elem_classes=["lib_head"]):
                        style_detail_back = gr.Button("← 返回总览", variant="secondary", scale=0)
                        style_detail_title = gr.Markdown(
                            "### 风格详情", elem_classes=["sec_title"], scale=1,
                        )
                    style_detail_image = gr.Image(
                        type="filepath", height=520, interactive=False, show_label=False,
                        elem_classes=["lib_detail_img"],
                    )
                    with gr.Group(visible=False, elem_classes=["style_refs_row"]) as style_refs_row:
                        style_refs_count = gr.Markdown("参考图 0 张", elem_classes=["sec_note"])
                        style_refs_gallery = gr.Gallery(
                            columns=3, height=100, object_fit="cover",
                            allow_preview=False, show_label=False, interactive=False,
                            elem_classes=["style_refs_gallery"],
                        )
                    with gr.Row():
                        style_ref_files = gr.Files(
                            label="添加参考图（可多选）", file_types=["image"],
                            file_count="multiple", type="filepath", scale=2,
                            elem_classes=["style_ref_files"],
                        )
                        style_ref_add_btn = gr.Button("➕ 添加到当前风格", variant="secondary", scale=0)
                    with gr.Row(visible=False) as style_ref_manage_row:
                        style_ref_picker = gr.Dropdown(
                            label="参考图", choices=[], value=None, scale=2,
                        )
                        style_ref_cover_btn = gr.Button("🖼 设为封面", variant="secondary", scale=0)
                        style_ref_del_btn = gr.Button("🗑 删除所选", variant="secondary", scale=0)
                style_browser_status = gr.Textbox(show_label=False, placeholder="待操作",
                                                  interactive=False)

            with gr.Group(visible=True, elem_id="elem_browser_view") as elem_browser_view:
                with gr.Row(elem_classes=["lib_head"]):
                    elem_browser_back = gr.Button("← 返回", variant="secondary", scale=0)
                    gr.Markdown("#### 🎭 元素角色库", elem_classes=["sec_title"], scale=1)
                    elem_browser_apply = gr.Button("✅ 采用所选", variant="primary", scale=0)
                    elem_import_btn = gr.Button("➕ 导入元素", variant="secondary", scale=0)
                with gr.Row(elem_classes=["elem_jump_row"]):
                    elem_jump_box = gr.Textbox(
                        placeholder="输入元素名，回车定位（支持唯一包含匹配）",
                        show_label=False, scale=1,
                    )
                    elem_jump_btn = gr.Button("🔍 定位", variant="secondary", scale=0)
                with gr.Row(elem_classes=["elem_tools_row"]):
                    gr.Markdown("排序", elem_classes=["sec_note"], scale=0)
                    elem_sort = gr.Radio(
                        choices=["名字", "最近更新"], value="名字",
                        show_label=False, scale=0,
                    )
                    gr.Markdown("来源", elem_classes=["sec_note"], scale=0)
                    elem_filter = gr.Dropdown(
                        choices=["全部", "有来源", "未记录"], value="全部",
                        show_label=False, scale=0, min_width=140,
                        elem_id="elem_source_dd",
                    )
                with gr.Group(visible=False, elem_classes=["elem_import_panel"]) as elem_import_panel:
                    with gr.Row():
                        elem_import_img = gr.Image(
                            label="元素图", type="pil", sources=["upload"], height=220, scale=1,
                        )
                        with gr.Column(scale=1):
                            elem_import_name = gr.Textbox(label="名字")
                            elem_import_desc = gr.Textbox(label="梗说明", lines=3)
                            elem_import_source = gr.Textbox(
                                label="来源（可选）",
                                placeholder="梗指南 / 小红书 / 朋友发的 / 热榜…",
                            )
                    with gr.Row():
                        elem_import_save = gr.Button("保存元素", variant="primary")
                        elem_import_cancel = gr.Button("取消", variant="secondary")
                with gr.Group(visible=True) as elem_grid_wrap:
                    elem_browser_gallery = gr.Gallery(
                        label="元素 / 角色卡片",
                        columns=4, height=560, object_fit="contain",
                        allow_preview=False, show_label=False,
                        elem_classes=["lib_gallery"],
                    )
                    elem_grid_empty = gr.Markdown(
                        "### 🎭 还没有元素 / 角色\n\n在「创作工坊 · ②设计」生成定妆图后点「保存到元素库」，卡片会出现在这里。",
                        elem_classes=["lib_empty"], visible=False,
                    )
                with gr.Group(visible=False) as elem_detail_wrap:
                    with gr.Row(elem_classes=["lib_head", "elem_detail_head"]):
                        elem_detail_back = gr.Button("← 返回总览", variant="secondary", scale=0)
                        elem_detail_title = gr.Markdown(
                            "### 元素详情", elem_classes=["sec_title"], scale=1,
                        )
                        elem_detail_source = gr.Markdown("来源：未记录", elem_classes=["sec_note"])
                        elem_edit_btn = gr.Button("✏️ 编辑元素", variant="secondary", scale=0)
                        elem_delete_btn = gr.Button("🗑 删除元素", variant="stop", scale=0)
                    with gr.Group(visible=False, elem_classes=["elem_confirm_row"]) as elem_delete_confirm_row:
                        elem_delete_confirm_text = gr.Markdown(
                            "确认删除？", elem_classes=["sec_note"],
                        )
                        with gr.Row():
                            elem_delete_confirm_btn = gr.Button("确认删除", variant="stop", scale=0)
                            elem_delete_cancel_btn = gr.Button("取消", variant="secondary", scale=0)
                    with gr.Group(visible=False, elem_classes=["elem_edit_panel"]) as elem_edit_panel:
                        elem_edit_name = gr.Textbox(label="名字", interactive=False)
                        elem_edit_desc = gr.Textbox(label="梗说明", lines=3)
                        elem_edit_source = gr.Textbox(label="来源（可选）")
                        elem_edit_img = gr.Image(
                            label="换图（不选则保留原图）", type="pil",
                            sources=["upload"], height=180,
                        )
                        with gr.Row():
                            elem_edit_save = gr.Button("保存修改", variant="primary")
                            elem_edit_cancel = gr.Button("取消", variant="secondary")
                    with gr.Group(visible=True) as elem_detail_body:
                        elem_detail_image = gr.Image(
                            type="filepath", height=520, interactive=False, show_label=False,
                            elem_classes=["lib_detail_img"],
                        )
                        elem_detail_desc = gr.Markdown("暂无说明", elem_classes=["sec_note"])
                elem_browser_status = gr.Textbox(show_label=False, placeholder="待操作",
                                                 interactive=False)

            with gr.Group(visible=True, elem_id="works_view") as works_view:
                with gr.Row(elem_classes=["lib_head"]):
                    works_browser_back = gr.Button("← 返回", variant="secondary", scale=0)
                    gr.Markdown("#### 🖼 作品库", elem_classes=["sec_title"], scale=1)
                    works_count = gr.Markdown("共 0 张", elem_classes=["sec_note"], scale=0)
                with gr.Group(visible=True) as works_grid_wrap:
                    works_gallery = gr.Gallery(
                        label="作品卡片",
                        columns=4, height=560, object_fit="contain",
                        allow_preview=False, show_label=False,
                        elem_classes=["lib_gallery"],
                    )
                    works_grid_empty = gr.Markdown(
                        "### 🖼 还没有作品\n\n在任一模块点「保存图片」，成品会自动归档到这里。",
                        elem_classes=["lib_empty"], visible=False,
                    )
                with gr.Group(visible=False) as works_detail_wrap:
                    with gr.Row(elem_classes=["lib_head"]):
                        works_detail_back = gr.Button("← 返回总览", variant="secondary", scale=0)
                        works_detail_title = gr.Markdown(
                            "### 作品详情", elem_classes=["sec_title"], scale=1,
                        )
                    works_detail_image = gr.Image(
                        type="filepath", height=520, interactive=False, show_label=False,
                        elem_classes=["lib_detail_img"],
                    )
                    works_meta1 = gr.Markdown("**文件名**：-")
                    works_meta2 = gr.Markdown("-")
                    with gr.Row():
                        works_send_btn = gr.Button("↩️ 送回调色", variant="secondary", scale=0)
                        works_delete_btn = gr.Button("🗑 删除", variant="secondary", scale=0)
                works_status = gr.Textbox(show_label=False, placeholder="待操作",
                                          interactive=False)

    # ============================================================
    # 103：更换头像浮层（点「取消」关闭）
    # ============================================================
    with gr.Group(visible=False, elem_id="avatar_dialog") as avatar_dialog:
        gr.Markdown(
            "<div class='av-title'>更换头像</div>"
            "<div class='av-sub'>上传一张图片，或从作品库里挑一张</div>",
            elem_id="avatar_head",
        )
        avatar_upload = gr.Image(
            type="filepath",
            sources=["upload"],
            label="上传图片（≤8MB）",
            height=180,
            elem_id="avatar_upload",
        )
        avatar_btn_upload = gr.Button(
            "用这张上传图", variant="primary", elem_id="avatar_btn_upload"
        )
        gr.Markdown("<div class='av-sep'>—— 或从作品库选 ——</div>")
        avatar_gallery = gr.Gallery(
            value=[str(p) for p in _collect_works(OUTPUTS_DIR, 12)[0]],
            columns=4,
            height=210,
            allow_preview=False,
            elem_id="avatar_gallery",
        )
        avatar_btn_work = gr.Button("用选中的作品", elem_id="avatar_btn_work")
        with gr.Row():
            avatar_btn_reset = gr.Button("恢复默认", elem_id="avatar_btn_reset")
            avatar_btn_close = gr.Button("取消", elem_id="avatar_btn_close")
        avatar_msg = gr.Markdown("", elem_id="avatar_msg")

    avatar_state = gr.BrowserState("", storage_key="image_studio_avatar_v1")
    # 103-fix：作品库缩略图被点选的那一张（gallery.select 写入；「用选中的作品」只认它）
    avatar_pick = gr.State("")

    # 头像相关事件：只接头像 / 弹层，queue=False 不排进业务队列
    def _avatar_open():
        return gr.update(visible=True), "", ""

    def _avatar_close():
        return gr.update(visible=False), "", ""

    avatar_hit.click(
        _avatar_open,
        inputs=[],
        outputs=[avatar_dialog, avatar_pick, avatar_msg],
        queue=False,
    )
    avatar_btn_close.click(
        _avatar_close,
        inputs=[],
        outputs=[avatar_dialog, avatar_pick, avatar_msg],
        queue=False,
    )
    avatar_gallery.select(
        _avatar_select,
        inputs=None,
        outputs=[avatar_pick, avatar_msg],
        queue=False,
    )
    _AVATAR_OUT = [avatar_img, avatar_state, avatar_dialog, avatar_msg, avatar_pick]
    avatar_btn_upload.click(
        _avatar_apply,
        inputs=[avatar_upload],
        outputs=_AVATAR_OUT,
        queue=False,
    )
    avatar_btn_work.click(
        _avatar_apply,
        inputs=[avatar_pick],
        outputs=_AVATAR_OUT,
        queue=False,
    )
    avatar_btn_reset.click(
        _avatar_reset,
        inputs=[],
        outputs=_AVATAR_OUT,
        queue=False,
    )
    app.load(_avatar_restore, inputs=[avatar_state], outputs=[avatar_img])

    # ============================================================
    # 事件绑定
    # ============================================================

    # —— 智能调色 ——
    inputs = [in_img] + sliders
    def _run_or_warn(img, *vals):
        if img is None:
            gr.Warning("⚠️ 请先上传图片再开始处理")
            return gr.update()
        return process_image(img, *vals)

    run_btn.click(_run_or_warn, inputs, out_img)
    in_img.change(process_image, inputs, out_img)
    for s in sliders:
        s.change(process_image, inputs, out_img)
    preset.change(apply_preset, [preset, in_img], sliders + [out_img])
    save_btn.click(save_image, out_img, save_info)
    ai_btn.click(ai_auto_tune, in_img, sliders + [out_img, ai_diagnosis])
    in_img.change(reset_on_clear, in_img, ai_diagnosis)

    # —— 风格渲染 ——
    style_gen_btn.click(
        lambda: gr.update(interactive=False, value="⏳ 生成中…"),
        outputs=style_gen_btn, queue=False,
    )
    style_gen_btn.click(stylize_image, inputs=[style_in_img, style_dropdown, style_extra, style_use_refs],
                        outputs=[style_out_img, style_status],
                        trigger_mode="once").then(
        lambda: gr.update(interactive=True, value="🎨 开始生成"),
        outputs=style_gen_btn,
    ).then(
        _style_compare_update,
        inputs=[style_in_img, style_out_img, style_status],
        outputs=[style_compare_acc, style_before_img, style_after_img],
    )
    style_in_img.change(_hide_style_compare, outputs=[style_compare_acc])
    style_send_btn.click(send_to_color, style_out_img, outputs=[in_img, main_tabs])
    style_save_btn.click(save_stylize, [style_out_img, style_dropdown], style_save_info)
    style_sample_gallery.select(
        _pick_style_sample,
        outputs=[style_in_img, style_status],
    )
    # 手动上传只改状态文案：不生成、不动风格/模式/补充描述
    style_in_img.upload(
        lambda: "✅ 已上传图片；选个风格，点「🎨 开始生成」。",
        outputs=[style_status],
    )
    style_in_img.clear(lambda: "", outputs=[style_status])

    # —— 我的风格创作（新增自定义风格 → 下拉自动刷新 + 选上）——
    def _refresh_style_dropdown(keep_name: str | None = None) -> gr.update:
        names = style_lab.list_styles()
        choices = [(style_lab.indented_name(s), s["name"]) for s in names]
        value = keep_name if keep_name and any(s["name"] == keep_name for s in names) else (names[0]["name"] if names else None)
        return gr.update(choices=choices, value=value)

    def _do_new_style_ai(name, desc, refs, hint):
        if not name or not name.strip():
            gr.Warning("⚠️ 请填写风格名称")
            return gr.update(), "⚠️ 请先填写风格名称"
        pil_list = _gr_files_to_pil_list(refs)
        if not pil_list:
            gr.Warning("⚠️ 请至少上传一张参考图（或改用「仅用文字创建风格」）")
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
            gr.Warning(f"❌ {e}")
            return gr.update(), f"❌ AI 提炼风格失败：{e}"
        dropdown_update = _refresh_style_dropdown(profile["name"])
        return dropdown_update, (
            f"✅ 已保存风格「{profile['name']}」（source={profile['source']}）\n"
            f"prompt 长度={len(profile.get('style_prompt', ''))}｜参考图 {len(profile.get('reference_filenames', []))} 张\n"
            f"已自动在上方下拉选中它，可直接试渲染。"
        )

    def _do_new_style_manual(name, desc, manual_prompt):
        if not name or not name.strip():
            gr.Warning("⚠️ 请填写风格名称")
            return gr.update(), "⚠️ 请先填写风格名称"
        if not manual_prompt or not manual_prompt.strip():
            gr.Warning("⚠️ 请填写风格 prompt")
            return gr.update(), "⚠️ 请填写风格 prompt（80~150 字，可直接用于生图）"
        try:
            profile = style_lab.create_style_manual(
                name=name.strip(),
                description=desc.strip(),
                style_prompt=manual_prompt.strip(),
            )
        except style_lab.StyleLabError as e:
            gr.Warning(f"❌ {e}")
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
            gr.Warning("⚠️ 请选父风格")
            return gr.update(), "⚠️ 请先选择父风格"
        if not child_n or not child_n.strip():
            gr.Warning("⚠️ 请填子风格名称")
            return gr.update(), "⚠️ 请填写子风格名称"
        if not variation_desc or not variation_desc.strip():
            gr.Warning("⚠️ 请填差异化描述")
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
            gr.Warning(f"❌ {e}")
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
            gr.Warning(f"❌ {e}")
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
            gr.Warning(f"❌ {e}")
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
        lambda: gr.update(interactive=False, value="⏳ 生成中…"),
        outputs=rd_gen_btn, queue=False,
    )
    rd_gen_btn.click(
        _do_role_gen,
        inputs=[rd_prompt, rd_refs, rd_ratio],
        outputs=[rd_preview, rd_status],
        concurrency_limit=1,
        trigger_mode="once",
    ).then(
        lambda: gr.update(interactive=True, value="🖼️ 生成角色定妆图"),
        outputs=rd_gen_btn,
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
    # 元素多选 change → 缩略图 Gallery（0 张时切空态）+ 刷新 choices
    def _elem_thumbs(names):
        items = _elem_multiselect_gallery(names)
        has = bool(items)
        return gr.update(value=items, visible=has), gr.update(visible=not has)

    elem_multiselect.change(
        _elem_thumbs,
        elem_multiselect, [elem_gallery, elem_thumb_empty],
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
            gr.Warning("⚠️ 请先选择主角角色")
            return gr.update(), "⚠️ 请先选择主角角色"
        # 风格智能扩写结果优先（「✅ 用于本次合成」写入）
        style = (style_override or "").strip() or style

        scene_prompt_from_state = (scene_state_val or {}).get("prompt", "")
        scene_text = scene_display_text or scene_prompt_from_state or ""
        scene_img = (scene_state_val or {}).get("img")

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
        except Exception:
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
                try:
                    total = meme_single.build_meme_prompt(
                        role=role_name or "", scene=scene_text,
                        elements="\n".join(elem_names or []),
                        style=style or "写实动漫风", title="", extra=extra or "",
                    )
                except Exception as e3:
                    gr.Warning(f"❌ 生成失败：{e3}")
                    return gr.update(), f"❌ 生成失败：{e3}"
        if not total or not str(total).strip():
            gr.Warning("❌ 生成失败：提示词为空")
            return gr.update(), "❌ 生成失败：提示词为空"
        if not elem_names:
            gr.Warning("⚠️ 还没选梗元素（可选，但建议选）")
        paras = [p for p in str(total).splitlines() if p.strip()]
        return total, f"✅ 已生成总提示词（第 {len(paras)} 段）"

    total_prompt_gen_btn.click(
        lambda: gr.update(interactive=False, value="⏳ 生成中…"),
        outputs=total_prompt_gen_btn, queue=False,
    )
    total_prompt_gen_btn.click(
        _do_total_prompt_gen,
        inputs=[meme_role, scene_prompt_display, elem_multiselect, meme_style, meme_extra,
                scene_state, expanded_style_state],
        outputs=[meme_prompt_full, meme_status],
        trigger_mode="once",
    ).then(
        lambda: gr.update(interactive=True, value="✨ 整体生成总提示词（多图多模态）"),
        outputs=total_prompt_gen_btn,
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

    # —— 资产库专属浏览视图（组件始终挂载，仅切换 view_switcher 的 class 控制显隐）——
    style_browser_index = gr.State(value=None)
    elem_browser_index = gr.State(value=None)
    elem_delete_pending = gr.State(value=None)
    elem_delete_timer = gr.Timer(4, active=False)
    elem_jump_ok = gr.State(value=False)

    # ===== 风格库浏览：打开 / 返回 / 选中 / 采用 =====
    def _open_style_browser():
        items, _ = _build_style_browser_items()
        has = bool(items)
        return (gr.update(elem_classes=["show-style"]),
                gr.update(value=items, visible=has), gr.update(value=None),
                "" if has else "还没有素材：先去风格渲染生成并保存一张",
                gr.update(visible=True), gr.update(visible=False),
                gr.update(visible=not has))

    nav_style_btn.click(
        _open_style_browser,
        outputs=[view_switcher, style_browser_gallery,
                 style_browser_index, style_browser_status,
                 style_grid_wrap, style_detail_wrap, style_grid_empty],
    )

    style_browser_back.click(
        lambda: gr.update(elem_classes=[]), outputs=[view_switcher],
    )

    def _on_style_select(evt: gr.SelectData):
        items, names = _build_style_browser_items()
        i = evt.index
        try:
            refs = style_lab.get_style_refs(names[i])
        except Exception:
            refs = []
        thumbs = [(str(p), p.name) for p in refs[:3]]
        has_refs = bool(refs)
        return (i, f"已选中风格：{names[i]}",
                gr.update(visible=False), gr.update(visible=True),
                gr.update(value=items[i][0]), f"### 🎨 {names[i]}",
                f"参考图 {len(refs)} 张",
                gr.update(value=thumbs, visible=has_refs),
                gr.update(visible=has_refs),
                gr.update(choices=[(p.name, f"refs/{p.name}") for p in refs], value=None),
                gr.update(visible=has_refs))

    style_browser_gallery.select(
        _on_style_select,
        outputs=[style_browser_index, style_browser_status,
                 style_grid_wrap, style_detail_wrap,
                 style_detail_image, style_detail_title,
                 style_refs_count, style_refs_gallery, style_refs_row,
                 style_ref_picker, style_ref_manage_row],
    )

    # ===== 风格参考图管理：添加 / 删除 / 设为封面 =====
    style_ref_pending = gr.State(value=None)
    style_ref_timer = gr.Timer(4, active=False)
    _ref_outputs = [style_browser_status, style_refs_count, style_refs_gallery,
                    style_refs_row, style_ref_picker, style_ref_manage_row,
                    style_browser_gallery, style_detail_image, style_dropdown,
                    style_ref_del_btn, style_ref_pending, style_ref_timer,
                    style_ref_files]

    def _current_style_name(idx):
        items, names = _build_style_browser_items()
        if idx is None or idx < 0 or idx >= len(names):
            return None
        return names[idx]

    def _style_dd_choices():
        return [(style_lab.indented_name(s), s["name"]) for s in style_lab.list_styles()]

    def _refs_refresh(name, status_text, dd_value):
        refs = style_lab.get_style_refs(name)
        total = len(refs)
        thumbs = [(str(p), p.name) for p in refs[:3]]
        items, names = _build_style_browser_items()
        cover = items[names.index(name)][0] if name in names else PLACEHOLDER_ASSET
        has = total > 0
        return (status_text,
                f"参考图 {total} 张",
                gr.update(value=thumbs, visible=has),
                gr.update(visible=has),
                gr.update(choices=[(p.name, f"refs/{p.name}") for p in refs], value=None),
                gr.update(visible=has),
                gr.update(value=items),
                gr.update(value=cover),
                gr.update(choices=_style_dd_choices(), value=dd_value or name),
                gr.update(value="🗑 删除所选"),
                None,
                gr.update(active=False),
                gr.update(value=None))

    def _refs_warn(text):
        return (text,) + tuple(gr.update() for _ in range(12))

    def _style_refs_add(idx, files, dd_value):
        name = _current_style_name(idx)
        if name is None:
            gr.Warning("⚠️ 请先选择一个风格")
            return _refs_warn("⚠️ 请先选择一个风格")
        if not files:
            gr.Warning("⚠️ 请先选择图片")
            return _refs_warn("⚠️ 请先选择图片")
        current = len(style_lab.get_style_refs(name))
        if current >= MAX_STYLE_REFS:
            gr.Warning(f"⚠️ 每个风格最多 {MAX_STYLE_REFS} 张参考图")
            return _refs_refresh(name, f"⚠️ 每个风格最多 {MAX_STYLE_REFS} 张参考图", dd_value)
        added = 0
        skipped = 0
        for f in files:
            if len(style_lab.get_style_refs(name)) >= MAX_STYLE_REFS:
                break
            path = getattr(f, "path", f)
            try:
                im = Image.open(path).convert("RGB")
            except Exception:
                skipped += 1
                continue
            try:
                style_lab.add_reference(name, im, max_refs=MAX_STYLE_REFS)
                added += 1
            except style_lab.StyleLabError:
                skipped += 1
        total = len(style_lab.get_style_refs(name))
        text = f"✅ 已添加 {added} 张参考图（共 {total} 张）"
        if skipped:
            text += f"，跳过 {skipped} 张"
        return _refs_refresh(name, text, dd_value)

    def _style_refs_cover(idx, picker, dd_value):
        name = _current_style_name(idx)
        if name is None:
            gr.Warning("⚠️ 请先选择一个风格")
            return _refs_warn("⚠️ 请先选择一个风格")
        if not picker:
            return _refs_warn("⚠️ 请先选择一张参考图")
        try:
            style_lab.set_cover_reference(name, picker)
        except style_lab.StyleLabError as e:
            return _refs_refresh(name, f"❌ 设为封面失败：{e}", dd_value)
        return _refs_refresh(name, f"✅ 已设为封面：{Path(picker).name}", dd_value)

    def _style_refs_delete(idx, picker, pending, dd_value):
        name = _current_style_name(idx)
        if name is None:
            gr.Warning("⚠️ 请先选择一个风格")
            return _refs_warn("⚠️ 请先选择一个风格")
        if not picker:
            return _refs_warn("⚠️ 请先选择一张参考图")
        token = f"{name}|{picker}"
        if pending == token:
            try:
                style_lab.remove_reference(name, picker)
            except style_lab.StyleLabError as e:
                return _refs_refresh(name, f"❌ 删除失败：{e}", dd_value)
            return _refs_refresh(name, f"✅ 已删除参考图：{Path(picker).name}", dd_value)
        gr.Warning("⚠️ 再点一次确认删除")
        return ("⚠️ 再点一次确认删除",
                gr.update(), gr.update(), gr.update(), gr.update(), gr.update(),
                gr.update(), gr.update(), gr.update(),
                gr.update(value="⚠️ 再点一次确认删除"),
                token, gr.update(active=True), gr.update())

    def _reset_style_ref_delete():
        return gr.update(value="🗑 删除所选"), None, gr.update(active=False)

    style_ref_add_btn.click(
        _style_refs_add,
        inputs=[style_browser_index, style_ref_files, style_dropdown],
        outputs=_ref_outputs,
    )
    style_ref_cover_btn.click(
        _style_refs_cover,
        inputs=[style_browser_index, style_ref_picker, style_dropdown],
        outputs=_ref_outputs,
    )
    style_ref_del_btn.click(
        _style_refs_delete,
        inputs=[style_browser_index, style_ref_picker, style_ref_pending, style_dropdown],
        outputs=_ref_outputs,
    )
    style_ref_timer.tick(
        _reset_style_ref_delete,
        outputs=[style_ref_del_btn, style_ref_pending, style_ref_timer],
    )

    style_detail_back.click(
        lambda: (gr.update(visible=True), gr.update(visible=False)),
        outputs=[style_grid_wrap, style_detail_wrap],
    )

    def _apply_style_browser(idx):
        if idx is None:
            return gr.update(), gr.update(), gr.update(), "⚠️ 请先点击一张风格卡片"
        _, names = _build_style_browser_items()
        name = names[idx]
        return (gr.update(elem_classes=[]),
                gr.update(selected="style"),
                gr.update(value=name),
                f"✅ 已采用风格「{name}」，可直接开始生成")

    style_browser_apply.click(
        _apply_style_browser,
        inputs=[style_browser_index],
        outputs=[view_switcher, main_tabs, style_dropdown, style_browser_status],
    )

    # ===== 元素角色库浏览：打开 / 返回 / 选中 / 采用 =====
    def _open_elem_browser():
        items, _ = _build_elem_browser_items()
        has = bool(items)
        return (gr.update(elem_classes=["show-elem"]),
                gr.update(value=items, visible=has), gr.update(value=None),
                "" if has else "还没有素材：先去 ②设计 生成并保存一张",
                gr.update(visible=True), gr.update(visible=False),
                gr.update(visible=not has))

    nav_elem_btn.click(
        _open_elem_browser,
        outputs=[view_switcher, elem_browser_gallery,
                 elem_browser_index, elem_browser_status,
                 elem_grid_wrap, elem_detail_wrap, elem_grid_empty],
    )

    elem_browser_back.click(
        lambda: gr.update(elem_classes=[]), outputs=[view_switcher],
    )

    # ===== 元素导入：展开 / 保存 / 取消 =====
    def _open_elem_import():
        """详情页点导入时先回总览，避免面板叠在详情上方。"""
        items, _ = _build_elem_browser_items()
        has = bool(items)
        return (gr.update(visible=True), gr.update(visible=True),
                gr.update(visible=False), None,
                gr.update(value=items, visible=has),
                gr.update(visible=not has))

    elem_import_btn.click(
        _open_elem_import,
        outputs=[elem_import_panel, elem_grid_wrap, elem_detail_wrap,
                 elem_browser_index, elem_browser_gallery, elem_grid_empty],
    ).then(
        lambda: (gr.update(visible=False), gr.update(value="🗑 删除元素"), None,
                 gr.update(active=False), gr.update(value=""),
                 gr.update(visible=False), gr.update(visible=True),
                 gr.update(value=""), gr.update(value=""),
                 gr.update(value=""), gr.update(value=None)),
        outputs=[elem_delete_confirm_row, elem_delete_btn, elem_delete_pending,
                 elem_delete_timer, elem_delete_confirm_text,
                 elem_edit_panel, elem_detail_body, elem_edit_name,
                 elem_edit_desc, elem_edit_source, elem_edit_img],
    )
    elem_import_cancel.click(
        lambda: gr.update(visible=False), outputs=[elem_import_panel],
    )

    def _save_elem_import(img, name, desc, source):
        global _ELEM_SOURCE_FILTER
        status, ok = _import_element(img, name, desc, source)
        if not ok:
            return (gr.update(), gr.update(), gr.update(), status,
                    gr.update(), gr.update(), gr.update(),
                    gr.update(), gr.update(), gr.update(), gr.update(),
                    gr.update())
        # 导入成功：回到全部筛选，保证新元素可见
        _ELEM_SOURCE_FILTER = "all"
        items, _ = _build_elem_browser_items()
        has = bool(items)
        return (gr.update(visible=False), gr.update(value=items, visible=has), None,
                status, gr.update(visible=True), gr.update(visible=False),
                gr.update(value=_elem_empty_message(), visible=not has),
                gr.update(value=""), gr.update(value=""), gr.update(value=None),
                gr.update(value=""), gr.update(value="全部"))

    elem_import_save.click(
        _save_elem_import,
        inputs=[elem_import_img, elem_import_name, elem_import_desc, elem_import_source],
        outputs=[elem_import_panel, elem_browser_gallery, elem_browser_index,
                 elem_browser_status, elem_grid_wrap, elem_detail_wrap,
                 elem_grid_empty, elem_import_name, elem_import_desc, elem_import_img,
                 elem_import_source, elem_filter],
    )

    # ===== 元素快速定位：按钮 / 回车 =====
    _elem_jump_outputs = [
        elem_browser_status, elem_browser_index, elem_grid_wrap,
        elem_detail_wrap, elem_detail_image, elem_detail_title,
        elem_detail_desc, elem_detail_source, elem_jump_ok, elem_import_panel,
    ]

    def _elem_jump(query):
        items, meta = _build_elem_browser_items()
        status, ok, idx = _locate_element(query, meta)
        if not ok:
            return (status, gr.update(), gr.update(), gr.update(), gr.update(),
                    gr.update(), gr.update(), gr.update(), False, gr.update())
        m = meta[idx]
        kind_text = "元素" if m["kind"] == "element" else "角色"
        return (status, idx, gr.update(visible=False), gr.update(visible=True),
                gr.update(value=items[idx][0]),
                f"### 🎭 {kind_text}：{m['name']}",
                m.get("description") or "暂无说明",
                _format_element_source(m.get("source", "")), True,
                gr.update(visible=False))

    def _reset_after_jump(ok):
        if not ok:
            return tuple(gr.update() for _ in range(11))
        return (gr.update(visible=False), gr.update(value="🗑 删除元素"),
                None, gr.update(active=False), gr.update(value=""),
                gr.update(visible=False), gr.update(visible=True),
                gr.update(value=""), gr.update(value=""),
                gr.update(value=""), gr.update(value=None))

    _elem_jump_then_outputs = [
        elem_delete_confirm_row, elem_delete_btn, elem_delete_pending,
        elem_delete_timer, elem_delete_confirm_text, elem_edit_panel,
        elem_detail_body, elem_edit_name, elem_edit_desc, elem_edit_source,
        elem_edit_img,
    ]

    elem_jump_btn.click(
        _elem_jump,
        inputs=[elem_jump_box],
        outputs=_elem_jump_outputs,
    ).then(_reset_after_jump, inputs=[elem_jump_ok],
           outputs=_elem_jump_then_outputs)
    elem_jump_box.submit(
        _elem_jump,
        inputs=[elem_jump_box],
        outputs=_elem_jump_outputs,
    ).then(_reset_after_jump, inputs=[elem_jump_ok],
           outputs=_elem_jump_then_outputs)

    def _on_elem_select(evt: gr.SelectData):
        items, meta = _build_elem_browser_items()
        i = evt.index
        m = meta[i]
        kind_text = "元素" if m["kind"] == "element" else "角色"
        return (i, f"已选中{kind_text}：{m['name']}",
                gr.update(visible=False), gr.update(visible=True),
                gr.update(value=items[i][0]),
                f"### 🎭 {kind_text}：{m['name']}",
                m.get("description") or "暂无说明")

    elem_browser_gallery.select(
        _on_elem_select,
        outputs=[elem_browser_index, elem_browser_status,
                 elem_grid_wrap, elem_detail_wrap,
                 elem_detail_image, elem_detail_title, elem_detail_desc],
    )
    # 切换卡片时复位删除确认（独立事件，保持既有 select outputs 契约不变）
    elem_browser_gallery.select(
        lambda: (gr.update(visible=False), gr.update(value="🗑 删除元素"),
                 None, gr.update(active=False), gr.update(value="")),
        outputs=[elem_delete_confirm_row, elem_delete_btn,
                 elem_delete_pending, elem_delete_timer, elem_delete_confirm_text],
    )
    # 切换卡片时同时退出编辑态
    elem_browser_gallery.select(
        lambda: (gr.update(visible=False), gr.update(visible=True)),
        outputs=[elem_edit_panel, elem_detail_body],
    )

    def _on_elem_select_source(evt: gr.SelectData):
        _, meta = _build_elem_browser_items()
        return _format_element_source(meta[evt.index].get("source", ""))

    elem_browser_gallery.select(
        _on_elem_select_source,
        outputs=[elem_detail_source],
    )

    # ===== 元素删除：两步确认 / 超时复位 / 取消 =====
    _elem_delete_outputs = [
        elem_delete_confirm_row, elem_delete_btn, elem_delete_pending,
        elem_delete_timer, elem_delete_confirm_text, elem_browser_status,
        elem_browser_gallery, elem_browser_index, elem_grid_wrap,
        elem_detail_wrap, elem_grid_empty,
    ]

    def _elem_delete_reset():
        return (gr.update(visible=False), gr.update(value="🗑 删除元素"),
                None, gr.update(active=False), gr.update(value=""))

    def _elem_delete_stage(idx, pending):
        """第一次点删除：只展开确认条，不删文件。"""
        if idx is None:
            return (*_elem_delete_reset(), "⚠️ 请先点击一张卡片",
                    gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
        _, meta = _build_elem_browser_items()
        if idx >= len(meta) or meta[idx]["kind"] != "element":
            return (*_elem_delete_reset(), "⚠️ 只能删除元素，角色请在角色管理中处理",
                    gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
        m = meta[idx]
        return (gr.update(visible=True), gr.update(value="再次点击确认删除"),
                m["name"], gr.update(active=True),
                gr.update(value=f"确认删除「{m['name']}」？"),
                "⚠️ 再点一次确认删除",
                gr.update(), gr.update(), gr.update(), gr.update(), gr.update())

    def _elem_delete_commit(name):
        status, ok = _delete_element_safe(name)
        if not ok:
            return (*_elem_delete_reset(), status,
                    gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
        items, _ = _build_elem_browser_items()
        has = bool(items)
        return (gr.update(visible=False), gr.update(value="🗑 删除元素"),
                None, gr.update(active=False), gr.update(value=""), status,
                gr.update(value=items, visible=has), None,
                gr.update(visible=True), gr.update(visible=False),
                gr.update(value=_elem_empty_message(), visible=not has))

    def _elem_delete_click(idx, pending):
        if pending is None:
            return _elem_delete_stage(idx, pending)
        return _elem_delete_commit(pending)

    elem_delete_btn.click(
        _elem_delete_click,
        inputs=[elem_browser_index, elem_delete_pending],
        outputs=_elem_delete_outputs,
    ).then(
        lambda: (gr.update(visible=False), gr.update(visible=True),
                 gr.update(value=""), gr.update(value=""),
                 gr.update(value=""), gr.update(value=None)),
        outputs=[elem_edit_panel, elem_detail_body, elem_edit_name,
                 elem_edit_desc, elem_edit_source, elem_edit_img],
    )
    elem_delete_confirm_btn.click(
        _elem_delete_commit,
        inputs=[elem_delete_pending],
        outputs=_elem_delete_outputs,
    )
    elem_delete_cancel_btn.click(
        _elem_delete_reset,
        outputs=_elem_delete_outputs[:5],
    )
    elem_delete_timer.tick(
        _elem_delete_reset,
        outputs=_elem_delete_outputs[:5],
    )

    # ===== 元素编辑：打开 / 保存 / 取消 =====
    _elem_edit_outputs = [
        elem_edit_panel, elem_edit_name, elem_edit_desc, elem_edit_source,
        elem_edit_img, elem_detail_body, elem_browser_status,
    ]

    def _open_elem_edit(idx):
        _, meta = _build_elem_browser_items()
        status, ok, name, desc, source = _elem_edit_prefill_full(idx, meta)
        if not ok:
            return (gr.update(), gr.update(), gr.update(), gr.update(),
                    gr.update(), gr.update(), status)
        return (gr.update(visible=True), gr.update(value=name),
                gr.update(value=desc), gr.update(value=source),
                gr.update(value=None), gr.update(visible=False), status)

    elem_edit_btn.click(
        _open_elem_edit,
        inputs=[elem_browser_index],
        outputs=_elem_edit_outputs,
    ).then(
        lambda: (gr.update(visible=False), gr.update(value="🗑 删除元素"),
                 None, gr.update(active=False), gr.update(value="")),
        outputs=[elem_delete_confirm_row, elem_delete_btn,
                 elem_delete_pending, elem_delete_timer, elem_delete_confirm_text],
    )

    def _save_elem_edit(name, desc, source, img):
        global _ELEM_SOURCE_FILTER
        status, ok = _update_element(name, desc, img, source)
        if not ok:
            return (gr.update(), gr.update(), gr.update(), gr.update(),
                    gr.update(), gr.update(), status, gr.update(), gr.update(),
                    gr.update(), gr.update(), gr.update(), gr.update())
        # 编辑成功：回到全部筛选，元素可能因来源变化被当前筛选隐藏
        _ELEM_SOURCE_FILTER = "all"
        try:
            elem, _ = elements.load_element(name)
        except Exception as e:
            return (gr.update(), gr.update(), gr.update(), gr.update(),
                    gr.update(), gr.update(), f"❌ 保存失败：{e}", gr.update(),
                    gr.update(), gr.update(), gr.update(), gr.update(),
                    gr.update())
        items, _ = _build_elem_browser_items()
        ref = elem.get("reference_filename", "")
        img_path = elements.ELEM_DIR / ref if ref else None
        value = str(img_path) if img_path and img_path.exists() else None
        return (gr.update(visible=False), gr.update(visible=True),
                gr.update(value=""), gr.update(value=""), gr.update(value=""),
                gr.update(value=None), status, gr.update(value=value),
                f"### 🎭 元素：{name}",
                elem.get("description") or "暂无说明",
                _format_element_source(elem.get("source", "")),
                gr.update(value=items), gr.update(value="全部"))

    elem_edit_save.click(
        _save_elem_edit,
        inputs=[elem_edit_name, elem_edit_desc, elem_edit_source, elem_edit_img],
        outputs=[elem_edit_panel, elem_detail_body, elem_edit_name,
                 elem_edit_desc, elem_edit_source, elem_edit_img,
                 elem_browser_status, elem_detail_image, elem_detail_title,
                 elem_detail_desc, elem_detail_source, elem_browser_gallery,
                 elem_filter],
    )

    def _cancel_elem_edit():
        return (gr.update(visible=False), gr.update(visible=True),
                gr.update(value=""), gr.update(value=""),
                gr.update(value=""), gr.update(value=None))

    elem_edit_cancel.click(
        _cancel_elem_edit,
        outputs=[elem_edit_panel, elem_detail_body, elem_edit_name,
                 elem_edit_desc, elem_edit_source, elem_edit_img],
    )

    elem_detail_back.click(
        lambda: (gr.update(visible=True), gr.update(visible=False),
                 gr.update(visible=False), gr.update(value="🗑 删除元素"),
                 None, gr.update(active=False), gr.update(value=""),
                 gr.update(visible=False), gr.update(visible=True),
                 gr.update(value=""), gr.update(value=""),
                 gr.update(value=""), gr.update(value=None)),
        outputs=[elem_grid_wrap, elem_detail_wrap, elem_delete_confirm_row,
                 elem_delete_btn, elem_delete_pending, elem_delete_timer,
                 elem_delete_confirm_text, elem_edit_panel, elem_detail_body,
                 elem_edit_name, elem_edit_desc, elem_edit_source, elem_edit_img],
    )

    # ===== 元素排序：名字 / 最近更新 =====
    def _on_elem_sort(mode_label):
        global _ELEM_SORT_MODE
        _ELEM_SORT_MODE = "recent" if mode_label == "最近更新" else "name"
        items, _ = _build_elem_browser_items()
        has = bool(items)
        return (gr.update(value=items, visible=has), None,
                gr.update(visible=True), gr.update(visible=False),
                gr.update(visible=not has), f"↕️ 排序：{mode_label}",
                *_elem_delete_reset(),
                gr.update(visible=False), gr.update(visible=True),
                gr.update(value=""), gr.update(value=""),
                gr.update(value=""), gr.update(value=None))

    elem_sort.change(
        _on_elem_sort,
        inputs=[elem_sort],
        outputs=[elem_browser_gallery, elem_browser_index, elem_grid_wrap,
                 elem_detail_wrap, elem_grid_empty, elem_browser_status,
                 elem_delete_confirm_row, elem_delete_btn, elem_delete_pending,
                 elem_delete_timer, elem_delete_confirm_text,
                 elem_edit_panel, elem_detail_body, elem_edit_name,
                 elem_edit_desc, elem_edit_source, elem_edit_img],
    )

    # ===== 来源筛选：全部 / 有来源 / 未记录 =====
    def _on_elem_filter(label):
        global _ELEM_SOURCE_FILTER
        _ELEM_SOURCE_FILTER = {
            "有来源": "with_source", "未记录": "no_source",
        }.get(label, "all")
        items, _ = _build_elem_browser_items()
        has = bool(items)
        return (gr.update(value=items, visible=has), None,
                gr.update(visible=True), gr.update(visible=False),
                gr.update(value=_elem_empty_message(), visible=not has),
                f"🔎 筛选：{label} · {len(items)} 张",
                *_elem_delete_reset(),
                gr.update(visible=False), gr.update(visible=True),
                gr.update(value=""), gr.update(value=""),
                gr.update(value=""), gr.update(value=None))

    # 用 .input 只响应用户操作，避免导入/编辑里编程改回「全部」时二次触发
    elem_filter.input(
        _on_elem_filter,
        inputs=[elem_filter],
        outputs=[elem_browser_gallery, elem_browser_index, elem_grid_wrap,
                 elem_detail_wrap, elem_grid_empty, elem_browser_status,
                 elem_delete_confirm_row, elem_delete_btn, elem_delete_pending,
                 elem_delete_timer, elem_delete_confirm_text,
                 elem_edit_panel, elem_detail_body, elem_edit_name,
                 elem_edit_desc, elem_edit_source, elem_edit_img],
    )

    def _apply_elem_browser(idx, current_elem_names):
        if idx is None:
            return gr.update(), gr.update(), gr.update(), gr.update(), gr.update(), "⚠️ 请先点击一张卡片"
        _, meta = _build_elem_browser_items()
        m = meta[idx]
        if m["kind"] == "element":
            chosen = list(current_elem_names or [])
            if m["name"] not in chosen:
                chosen.append(m["name"])
            return (gr.update(elem_classes=[]),
                    gr.update(selected="studio"),
                    gr.update(selected="step_compose"),
                    gr.update(value=chosen),
                    gr.update(),
                    f"✅ 已把元素「{m['name']}」加入合成清单")
        return (gr.update(elem_classes=[]),
                gr.update(selected="studio"),
                gr.update(selected="step_prepare"),
                gr.update(),
                gr.update(value=m["name"]),
                f"✅ 已采用角色「{m['name']}」为当前主角")

    elem_browser_apply.click(
        _apply_elem_browser,
        inputs=[elem_browser_index, elem_multiselect],
        outputs=[view_switcher, main_tabs, studio_steps, elem_multiselect,
                 meme_role, elem_browser_status],
    )

    # ===== 作品库：打开 / 详情 / 送回调色 / 两步删除 =====
    works_index = gr.State(value=None)
    works_meta_state = gr.State(value=[])
    works_pending = gr.State(value=None)
    works_timer = gr.Timer(3, active=False)

    def _works_payload():
        files, total = _collect_works(OUTPUTS_DIR)
        items = [(str(p), p.name) for p in files]
        metas = [_work_meta(p) for p in files]
        count = f"共 {total} 张"
        note = "" if total <= WORKS_LIMIT else f"仅显示最近 {WORKS_LIMIT} 张，更早的请在 outputs 目录查看"
        return items, metas, bool(items), count, note

    def _open_works_browser():
        items, metas, has, count, note = _works_payload()
        return (gr.update(elem_classes=["show-works"]),
                gr.update(value=items, visible=has), gr.update(visible=not has),
                count, note,
                gr.update(visible=True), gr.update(visible=False),
                metas, gr.update(value="🗑 删除"), None, gr.update(active=False))

    nav_works_btn.click(
        _open_works_browser,
        outputs=[view_switcher, works_gallery, works_grid_empty, works_count, works_status,
                 works_grid_wrap, works_detail_wrap, works_meta_state,
                 works_delete_btn, works_pending, works_timer],
    )

    works_browser_back.click(
        lambda: gr.update(elem_classes=[]), outputs=[view_switcher],
    )

    def _on_work_select(evt: gr.SelectData, metas):
        i = evt.index
        m = metas[i]
        return (i, f"### 🖼 {m['name']}", gr.update(value=m["path"]),
                f"**文件名**：{m['name']}", f"{m['time']} · {m['dims']} · {m['size']}",
                gr.update(visible=False), gr.update(visible=True),
                gr.update(value="🗑 删除"), None, gr.update(active=False),
                f"已选中作品：{m['name']}")

    works_gallery.select(
        _on_work_select,
        inputs=[works_meta_state],
        outputs=[works_index, works_detail_title, works_detail_image,
                 works_meta1, works_meta2, works_grid_wrap, works_detail_wrap,
                 works_delete_btn, works_pending, works_timer, works_status],
    )

    works_detail_back.click(
        lambda: (gr.update(visible=True), gr.update(visible=False),
                 gr.update(value="🗑 删除"), None, gr.update(active=False)),
        outputs=[works_grid_wrap, works_detail_wrap, works_delete_btn,
                 works_pending, works_timer],
    )

    def _works_delete(idx, metas, pending):
        if idx is None or not metas or idx >= len(metas):
            return (gr.update(), gr.update(), gr.update(), "⚠️ 请先选择一张作品",
                    gr.update(), gr.update(), gr.update(value="🗑 删除"),
                    metas, None, gr.update(active=False), idx)
        m = metas[idx]
        path = m["path"]
        if pending == path:
            if not _is_deletable_work(path):
                return (gr.update(), gr.update(), gr.update(), "❌ 只能删除 outputs 内的图片文件",
                        gr.update(), gr.update(), gr.update(value="🗑 删除"),
                        metas, None, gr.update(active=False), idx)
            try:
                Path(path).unlink()
            except OSError as e:
                return (gr.update(), gr.update(), gr.update(), f"❌ 删除失败：{e}",
                        gr.update(), gr.update(), gr.update(value="🗑 删除"),
                        metas, None, gr.update(active=False), idx)
            items, new_metas, has, count, _ = _works_payload()
            return (gr.update(value=items, visible=has), gr.update(visible=not has),
                    gr.update(value=count), f"✅ 已删除 {m['name']}",
                    gr.update(visible=True), gr.update(visible=False),
                    gr.update(value="🗑 删除"), new_metas, None,
                    gr.update(active=False), None)
        return (gr.update(), gr.update(), gr.update(), "⚠️ 再点一次确认删除",
                gr.update(), gr.update(), gr.update(value="⚠️ 再点一次确认删除"),
                metas, path, gr.update(active=True), idx)

    works_delete_btn.click(
        _works_delete,
        inputs=[works_index, works_meta_state, works_pending],
        outputs=[works_gallery, works_grid_empty, works_count, works_status,
                 works_grid_wrap, works_detail_wrap, works_delete_btn,
                 works_meta_state, works_pending, works_timer, works_index],
    )

    def _reset_works_delete():
        return gr.update(value="🗑 删除"), None, gr.update(active=False)

    works_timer.tick(
        _reset_works_delete,
        outputs=[works_delete_btn, works_pending, works_timer],
    )

    def _works_send(idx, metas):
        if idx is None or not metas or idx >= len(metas):
            return gr.update(), gr.update(), gr.update(), "⚠️ 请先选择一张作品"
        m = metas[idx]
        try:
            img = Image.open(m["path"]).convert("RGB")
        except Exception as e:
            return gr.update(), gr.update(), gr.update(), f"❌ 读取图片失败：{e}"
        return (img, gr.update(selected="color"), gr.update(elem_classes=[]),
                f"✅ 已送回调色：{m['name']}")

    works_send_btn.click(
        _works_send,
        inputs=[works_index, works_meta_state],
        outputs=[in_img, main_tabs, view_switcher, works_status],
    )

    # —— v82-4 / v83-1：手动三 Tab 顶部的「← 回到创作助手」（回独立门户态）——
    def _back_to_agent():
        return gr.update(selected="agent"), gr.update(elem_classes=["show-agent"])

    back_agent_color.click(_back_to_agent, outputs=[main_tabs, view_switcher])
    back_agent_style.click(_back_to_agent, outputs=[main_tabs, view_switcher])
    back_agent_studio.click(_back_to_agent, outputs=[main_tabs, view_switcher])

    # v83-1：「🛠 手动调试」→ 手动工作区首页（创作工坊 ① 准备页）
    manual_btn.click(
        lambda: (
            gr.update(selected="studio"),
            gr.update(elem_classes=[]),
            gr.update(selected="step_prepare"),
        ),
        outputs=[main_tabs, view_switcher, studio_steps],
    )
    # v83-3（131 号）：右下角悬浮球 → 开 / 关「悬浮助手小窗」
    agent_float.click(
        lambda opened: (gr.update(visible=not opened), not opened),
        inputs=[float_open],
        outputs=[agent_float_panel, float_open],
    )
    float_close.click(
        lambda: (gr.update(visible=False), False),
        outputs=[agent_float_panel, float_open],
    )
    # 「回到创作助手」：回门户态，顺手收起小窗
    float_home.click(
        lambda: _back_to_agent() + (gr.update(visible=False), False),
        outputs=[main_tabs, view_switcher, agent_float_panel, float_open],
    )

    def _float_to_agent(msg):
        """小窗里说一句：把话塞进助手的输入框，随后由同一条发送链发出去。"""
        text = str(msg or "").strip()
        return _back_to_agent() + (
            gr.update(value=text),
            gr.update(value=""),
            gr.update(visible=False),
            False,
        )

    _float_chain = float_send.click(
        _float_to_agent,
        inputs=[float_in],
        outputs=[
            main_tabs, view_switcher, _agent_panel["chat_in"], float_in,
            agent_float_panel, float_open,
        ],
    )
    # 与 chat_send 完全同一条链（含打字确认那一步），空串时 _on_chat 原样返回
    _float_chain.then(
        _agent_panel["send_fn"],
        inputs=_agent_panel["send_inputs"],
        outputs=_agent_panel["send_outputs"],
    ).then(
        _agent_panel["confirm_fn"],
        inputs=_agent_panel["confirm_inputs"],
        outputs=_agent_panel["confirm_outputs"],
    )

    # 侧栏一级导航：创作助手（首页）+ 手动微调三大模块
    nav_agent_btn.click(_back_to_agent, outputs=[main_tabs, view_switcher])
    nav_color_btn.click(
        lambda: (gr.update(selected="color"), gr.update(elem_classes=[])),
        outputs=[main_tabs, view_switcher],
    )
    nav_render_btn.click(
        lambda: (gr.update(selected="style"), gr.update(elem_classes=[])),
        outputs=[main_tabs, view_switcher],
    )
    nav_studio_btn.click(
        lambda: (gr.update(selected="studio"), gr.update(elem_classes=[])),
        outputs=[main_tabs, view_switcher],
    )
    # —— v82：「⚙」切换右侧参数抽屉（absolute 贴在面板右侧，不挤压对话列）——
    params_open = gr.State(False)
    agent_params_toggle.click(
        lambda opened: (gr.update(visible=not opened), not opened),
        inputs=[params_open],
        outputs=[_agent_panel["params"], params_open],
    )
    _agent_panel["params_close"].click(
        lambda: (gr.update(visible=False), False),
        outputs=[_agent_panel["params"], params_open],
    )

    def _tune_jump(pending):
        """去手动微调：跳对应主 Tab，并把风格/原图带过去。"""
        state = dict(pending or {})
        intent = dict(state.get("intent") or {})
        kind = str(intent.get("scenario") or "style")
        tab = {
            "style": "style",
            "compose": "studio",
            "color": "color",
            "meme": "studio",
            "element": "style",
        }.get(kind, "style")
        style_value = str(intent.get("style") or "")
        image = str(state.get("image") or "")
        return (
            gr.update(selected=tab),
            gr.update(elem_classes=[]),
            gr.update(value=style_value) if style_value else gr.update(),
            gr.update(value=image) if (image and tab == "style") else gr.update(),
        )

    _agent_panel["chat_tune"].click(
        _tune_jump,
        inputs=[_agent_panel["chat_state"]],
        outputs=[main_tabs, view_switcher, style_dropdown, style_in_img],
    )

    # —— v83-2：左栏「细节调试」三个入口 ——
    def _tune_jump_style(pending):
        """🎨 风格：跳风格渲染页，回填这次的风格名 + 原图。"""
        state = dict(pending or {})
        intent = dict(state.get("intent") or {})
        style_value = str(intent.get("style") or state.get("style") or "")
        image = str(state.get("image") or "")
        return (
            gr.update(selected="style"),
            gr.update(elem_classes=[]),
            gr.update(value=style_value) if style_value else gr.update(),
            gr.update(value=image) if image else gr.update(),
        )

    def _tune_jump_img(pending):
        """🖼 原图：跳风格渲染页，只把这次的原图带过去。"""
        state = dict(pending or {})
        image = str(state.get("image") or "")
        return (
            gr.update(selected="style"),
            gr.update(elem_classes=[]),
            gr.update(),
            gr.update(value=image) if image else gr.update(),
        )

    _tune_outputs = [main_tabs, view_switcher, style_dropdown, style_in_img]
    _agent_panel["tune_go_style"].click(
        _tune_jump_style, inputs=[_agent_panel["chat_state"]], outputs=_tune_outputs
    )
    _agent_panel["tune_go_img"].click(
        _tune_jump_img, inputs=[_agent_panel["chat_state"]], outputs=_tune_outputs
    )
    _agent_panel["tune_go_more"].click(
        lambda opened: (gr.update(visible=True), True),
        inputs=[params_open],
        outputs=[_agent_panel["params"], params_open],
    )

    # —— A4-4：刷新后把本地「创作记忆」灌回左侧栏（只读 localStorage，不出网）——
    app.load(
        ui_memory_bootstrap,
        inputs=[_agent_panel["memory_store"]],
        outputs=[_agent_panel["memory_list"], _agent_panel["memory_hint"]],
    )

    # —— ✏️ 自定义风格（收进风格下拉，轻量小框）——
    meme_style.change(_do_custom_style_visible, meme_style, [custom_box, expanded_style_state])
    custom_apply_btn.click(_do_custom_style_apply, custom_brief, [expanded_style_state, custom_status])


if __name__ == "__main__":
    app.launch(inbrowser=True, show_error=True, theme=THEME, css=CUSTOM_CSS)


