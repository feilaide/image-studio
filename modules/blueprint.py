"""MemeBlueprint：结构化大成图蓝图 + 强约束 prompt + 出图后多模态回看。

v23 新增，零真实网络调用（回看复用 ark_chat.call_ark_chat）。
旧 build_meme_prompt / generate_single 保持不变（向后兼容）。
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

from modules import ark_chat


# ----------------------------------------------------------
# 异常
# ----------------------------------------------------------

class BlueprintError(Exception):
    """蓝图校验失败。消息为中文。"""


# ----------------------------------------------------------
# 参考：用 meme._pil_to_data_url（与 generate_single 一致）
# ----------------------------------------------------------

def _pil_to_data_url(img: Image.Image) -> str:
    """PIL → data URL。优先复用 meme._pil_to_data_url；不可用时本模块自实现。"""
    try:
        from modules.meme import _pil_to_data_url as _m_p2d  # type: ignore
        return _m_p2d(img)
    except Exception:
        if img.mode != "RGB":
            img = img.convert("RGB")
        import base64
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


# ----------------------------------------------------------
# 校验
# ----------------------------------------------------------

_REQUIRED_FIELDS = [
    ("subject", "identity"),
    ("subject", "weight"),
    ("subject", "framing"),
    ("outfit", "anatomy_constraint"),
    ("style", "direction"),
]


def validate_blueprint(blueprint: Any) -> dict:
    """校验 + 清洗蓝图。必填字段缺失抛 BlueprintError；数组字段缺省补空列表。

    不抛异常时返回清洗后的 dict（不修改入参）。
    """
    if not isinstance(blueprint, dict):
        raise BlueprintError("蓝图必须是 JSON 对象（dict），不能是列表或其他类型")

    bp: dict = json.loads(json.dumps(blueprint))  # 深拷贝，不污染入参

    for parent, key in _REQUIRED_FIELDS:
        node = bp.get(parent) if isinstance(bp.get(parent), dict) else None
        val = node.get(key, "").strip() if node is not None else ""
        if not val:
            raise BlueprintError(f"蓝图必填字段缺失：{parent}.{key}")

    # 数组字段：缺省补空列表
    for arr_key in ("props", "companions", "negative"):
        if not isinstance(bp.get(arr_key), list):
            bp[arr_key] = []

    # props/companions 每项校验必须有 name
    for i, p in enumerate(bp["props"]):
        if not isinstance(p, dict) or not str(p.get("name", "")).strip():
            raise BlueprintError(f"props[{i}] 必须是对象且含 name 字段")
    for i, c in enumerate(bp["companions"]):
        if not isinstance(c, dict) or not str(c.get("name", "")).strip():
            raise BlueprintError(f"companions[{i}] 必须是对象且含 name 字段")

    # style.avoid 缺省补空列表
    if not isinstance(bp.get("style", {}).get("avoid"), list):
        bp["style"]["avoid"] = []

    return bp


# ----------------------------------------------------------
# 强约束 prompt 拼装
# ----------------------------------------------------------

def build_blueprint_prompt(
    blueprint: dict,
    role_ref_hint: str = "",
    extra_ref_hints: list[str] | None = None,
) -> str:
    """把蓝图按固定 7 段顺序拼强约束中文 prompt。

    - 绝不出现旧 "衣着与参考图一致" 措辞
    - anatomy_constraint 逐字进入 prompt
    - 额外参考图用途声明（鳄鱼禁四足等）通过 role_ref_hint / extra_ref_hints 拼入
    """
    bp = validate_blueprint(blueprint)  # 校验 + 清洗

    subj = bp["subject"]
    outfit = bp["outfit"]
    scene = bp.get("scene", {})
    style = bp["style"]
    props = bp.get("props", [])
    comps = bp.get("companions", [])
    negative = bp.get("negative", [])

    lines: list[str] = []

    # 1. 画风与基调
    avoid_list = style.get("avoid", []) or []
    avoid_text = f"，坚决避免：{'、'.join(avoid_list)}" if avoid_list else ""
    mood_text = f"，氛围要求：{style.get('mood', '')}" if style.get("mood") else ""
    lines.append(
        f"【画风基调】整体画面画风为「{style['direction']}」{mood_text}{avoid_text}。"
    )

    # 2. 主体
    lines.append(
        f"【主体】画面有且仅有一个主角：{subj.get('name', '主角')}。"
        f"角色识别特征必须保留：{subj['identity']}。"
        f"主体权重为 {subj['weight']}，构图要求：{subj['framing']}。"
        f"绝对保证五官清晰可见、是画面视觉焦点。"
    )

    # 3. 服装 / 皮套（硬约束：先说明"是穿着的服装"，再 anatomy_constraint 逐字）
    outfit_parts = [
        f"【服装】主角穿着：{outfit.get('type', '')}。",
        f"皮质/服装来源参考：{outfit.get('source_character', '')}。",
    ]
    if outfit.get("details", "").strip():
        outfit_parts.append(f"细节：{outfit['details']}。")
    outfit_parts.append(
        f"【硬约束 - 解剖结构，必须严格遵守】{outfit['anatomy_constraint']}。"
    )
    lines.append(" ".join(outfit_parts))

    # 4. 道具
    if props:
        prop_lines = []
        for p in props:
            keep = "（必须完整保留、不能遗漏）" if p.get("must_keep") else ""
            pos = p.get("position", "").strip()
            prop_lines.append(
                f"- {p['name']}{keep}，位置要求：{pos}"
            )
        lines.append("【道具】画面需出现以下道具，位置与完整性必须严格遵守：\n" + "\n".join(prop_lines))
    else:
        lines.append("【道具】无额外道具要求。")

    # 5. 同伴
    if comps:
        comp_lines = []
        for c in comps:
            comp_lines.append(
                f"- {c['name']}：外观 {c.get('details', '')}。"
                f"位置必须固定：{c.get('position', '')}。"
                f"比例尺度：{c.get('scale', '明显小于主角，作为彩蛋')}。"
            )
        lines.append(
            "【同伴/彩蛋角色】以下角色位置、比例固定（不得自由发挥）：\n" + "\n".join(comp_lines)
        )
    else:
        lines.append("【同伴】无同伴角色。")

    # 6. 场景（叙事 + 纵深，禁止空背景）
    scene_parts = []
    if scene.get("place", "").strip():
        scene_parts.append(f"场景地点：{scene['place']}。")
    if scene.get("depth", "").strip():
        scene_parts.append(f"纵深与层次：{scene['depth']}。")
    if scene.get("rule", "").strip():
        scene_parts.append(f"规则：{scene['rule']}。")
    if scene_parts:
        lines.append("【场景】" + " ".join(scene_parts))
    else:
        lines.append("【场景】注意：必须有具体场景与叙事信息，禁止空泛纯色背景。")

    # 7. 参考图用途声明（主角图定身份 + 额外参考图用途说明）
    ref_lines: list[str] = []
    if role_ref_hint.strip():
        ref_lines.append(f"【参考图 · 主角】{role_ref_hint.strip()}")
    if extra_ref_hints:
        for h in extra_ref_hints:
            if h and str(h).strip():
                ref_lines.append(f"【参考图 · 额外】{str(h).strip()}")
    if ref_lines:
        lines.append(" ".join(ref_lines))

    # 8. 负面约束（收尾）
    if negative:
        lines.append(
            "【负面约束 · 严格禁止出现】"
            + "；".join(str(x).strip() for x in negative if str(x).strip())
            + "。"
        )
    else:
        lines.append("【负面约束】无额外负面约束。")

    # 9. 旧措辞显式否定（关键：绝不允许蓝图 prompt 主体部分出现旧泛化措辞）
    lines.append(
        "【优先级声明】保留主体 identity 列出的识别特征；服装、道具、场景、风格一律以本蓝图为准，"
        "不使用旧自由文本通路的泛化性衣着指令。"
    )

    return "\n\n".join(lines)


# ----------------------------------------------------------
# 自然语言 → 蓝图（普通用户入口，无需手写 JSON）
# ----------------------------------------------------------

_BLUEPRINT_DRAFT_SYSTEM = """你是资深游戏 / 影视美术总监兼技术策划，负责把用户的口语化画面描述翻译成可直接驱动 AI 生图的结构化「蓝图」JSON。

只输出一个 JSON 对象（不要 Markdown 代码块、不要解释、不要多余文字），字段结构必须严格如下：
{
  "subject": {"name": "", "identity": "", "weight": "primary", "framing": "全身入镜"},
  "outfit": {"type": "", "source_character": "", "details": "", "anatomy_constraint": ""},
  "style": {"direction": "", "mood": "", "avoid": []},
  "props": [{"name": "", "position": "", "must_keep": true}],
  "companions": [{"name": "", "details": "", "position": "", "scale": ""}],
  "scene": {"place": "", "depth": "", "rule": ""},
  "negative": []
}

硬性要求：
1. 保留用户明确提到的所有内容（人物、动作、道具、场景、情绪、风格倾向），不得遗漏、不得改变原意。
2. 用户没说全的必填字段要合理补默认值，绝不能留空导致校验失败：
   - subject.weight 默认 "primary"；subject.framing 默认 "全身入镜"
   - style.direction 必须给出明确画风（用户未指定时用"游戏原画叙事插画"）
   - scene 必须有具体地点与非空泛背景；补 depth（前中后景层次）与 rule（画面规则）
3. 防崩硬约束（尤其涉及穿皮套 / 换装 / 多角色 / 拟人形象时）：anatomy_constraint 必须写明
   "全图一人两足直立，禁止额外四肢、禁止角色融合、禁止多余肢体"，并根据服装类型补充细节。
4. negative 自动补齐常见崩坏项（如：多余肢体、角色融合、五官模糊、文字水印、画面脏乱）。
5. props / companions 若用户未提及则为空数组；提及则必须给 position。
6. identity 写角色最具辨识度的视觉特征（发型/配色/标志物），不要写性格或剧情。
"""


_DEFAULT_ANATOMY = "全图一人两足直立，禁止额外四肢、禁止角色融合、禁止多余肢体"
_DEFAULT_NEGATIVE = ["多余肢体", "角色融合", "五官模糊", "文字水印", "画面脏乱"]


def _fill_required_defaults(bp: dict) -> dict:
    """AI 漏填必填字段时补合理默认，避免校验失败（保留 AI 已给的值）。"""
    for k in ("subject", "outfit", "style", "scene"):
        if not isinstance(bp.get(k), dict):
            bp[k] = {}
    s, o, st, sc = bp["subject"], bp["outfit"], bp["style"], bp["scene"]

    def _txt(d, key):
        return str(d.get(key, "") or "").strip()

    if not _txt(s, "name"):
        s["name"] = "主角"
    if not _txt(s, "identity"):
        s["identity"] = "保留角色标志性发型、配色与标志物"
    if not _txt(s, "weight"):
        s["weight"] = "primary"
    if not _txt(s, "framing"):
        s["framing"] = "全身入镜"

    if not _txt(o, "type"):
        o["type"] = "日常服装"
    if not _txt(o, "anatomy_constraint"):
        o["anatomy_constraint"] = _DEFAULT_ANATOMY

    if not _txt(st, "direction"):
        st["direction"] = "游戏原画叙事插画"

    if not _txt(sc, "place"):
        sc["place"] = "与事件相符的具体场景"
    if not _txt(sc, "depth"):
        sc["depth"] = "前中后景层次分明"
    if not _txt(sc, "rule"):
        sc["rule"] = "禁止空泛纯色背景"

    if not isinstance(bp.get("negative"), list) or not bp["negative"]:
        bp["negative"] = list(_DEFAULT_NEGATIVE)

    return bp


def draft_blueprint_from_text(natural_text: str, role_hint: str = "") -> dict:
    """自然语言画面描述 → 蓝图 JSON（已校验/补全）。

    调 ark_chat 转 JSON → extract_json → 补默认 → validate_blueprint 校验补全。
    返回清洗后的蓝图 dict；空输入 / 方舟返回空 / 坏 JSON / 校验失败抛 BlueprintError。
    """
    if not natural_text or not natural_text.strip():
        raise BlueprintError("请先用一句话描述画面内容")

    user_lines = [f"用户的画面描述：{natural_text.strip()}"]
    if role_hint and role_hint.strip():
        user_lines.append(f"主角信息补充：{role_hint.strip()}")
    user_lines.append("请据此输出符合 schema 的蓝图 JSON。")
    user_prompt = "\n".join(user_lines)

    raw = ark_chat.call_ark_chat(
        system_prompt=_BLUEPRINT_DRAFT_SYSTEM,
        user_prompt=user_prompt,
        timeout=45,
    )
    if not raw or not str(raw).strip():
        raise BlueprintError("AI 生成蓝图失败：方舟返回为空（可能未配置 ARK_API_KEY）")

    parsed = ark_chat.extract_json(raw)
    if not isinstance(parsed, dict):
        raise BlueprintError(f"AI 生成蓝图失败：返回内容不是合法 JSON（原始片段：{str(raw)[:120]}...）")

    return validate_blueprint(_fill_required_defaults(parsed))


# ----------------------------------------------------------
# 统一最终提示词管线（蓝图内置，用户无感）
# ----------------------------------------------------------

_POLISH_SYSTEM = """你是资深 AI 生图提示词工程师。输入是一段按固定段落组织的强约束画面骨架。

请把它改写成一段连贯、自然、可直接用于 AI 生图的中文提示词，要求：
1. 必须逐字保留解剖硬约束（如"全图一人两足直立，禁止额外四肢、禁止角色融合、禁止多余肢体"），不得改写、删减、弱化
2. 必须完整保留负面清单里的每一个禁止项，不得删减
3. 不得新增骨架里没有的角色、道具、场景元素
4. 只做语言融合与表达优化：合并同义描述、调整语序、补充衔接词，让整段读起来自然流畅
5. 直接输出提示词正文，不要标题、不要分段编号、不要 Markdown、不要任何解释
"""


def build_intent_text(role_name, scene_text, elem_names, style, extra) -> str:
    """把合成区各字段拼成一段完整、自洽的自然语言创作意图（供 draft 使用）。"""
    parts: list[str] = []

    role = (role_name or "").strip()
    if role:
        parts.append(f"主角是「{role}」。")

    scene = (scene_text or "").strip()
    if scene:
        parts.append(f"场景：{scene}。")

    names = [str(e).strip() for e in (elem_names or []) if str(e).strip()]
    if names:
        parts.append(f"画面需要包含这些元素：{'、'.join(names)}。")

    st = (style or "").strip()
    if st:
        parts.append(f"整体画风：{st}。")

    ex = (extra or "").strip()
    if ex:
        parts.append(f"补充要求：{ex}。")

    if not parts:
        return ""
    return "请绘制一张完整的梗图。" + "".join(parts)


def _strip_code_fence(text: str) -> str:
    """剥掉模型偶尔包上的 ``` 代码块围栏。"""
    t = str(text).strip()
    if t.startswith("```"):
        t = t.strip("`").strip()
        if "\n" in t:
            first, rest = t.split("\n", 1)
            if first.strip().lower() in ("text", "markdown", "中文", ""):
                t = rest.strip()
    return t


def _polish_prompt(skeleton: str, must_keep: list[str]) -> str:
    """把骨架润色成流畅提示词；若硬约束/负面项丢失则返回空串（由调用方回退骨架）。"""
    if not skeleton or not skeleton.strip():
        return ""
    try:
        raw = ark_chat.call_ark_chat(
            system_prompt=_POLISH_SYSTEM,
            user_prompt=skeleton,
            timeout=60,
        )
    except Exception:
        return ""
    if not raw or not str(raw).strip():
        return ""

    text = _strip_code_fence(raw)

    # 硬约束与负面清单必须逐字保留，否则视为润色失败
    for frag in must_keep:
        if frag and frag not in text:
            return ""
    return text


def compose_final_prompt(
    role_name, scene_text, elem_names, style, extra,
    role_ref_hint: str = "", extra_ref_hints: list[str] | None = None,
) -> str:
    """统一最终提示词管线（蓝图内置，用户无感），逐级容错。

    1. build_intent_text → draft_blueprint_from_text 得结构化蓝图（自动补硬约束/负面）
    2. build_blueprint_prompt 得强约束骨架
    3. 用 _POLISH_SYSTEM 再调一次 ark_chat，把骨架润色成流畅、保留全部硬约束的最终提示词

    任一步失败逐级回退：polish 失败 → 返回骨架；draft 失败 → 抛 BlueprintError 由调用方走旧兜底。
    """
    intent = build_intent_text(role_name, scene_text, elem_names, style, extra)
    if not intent:
        raise BlueprintError("创作意图为空，无法生成提示词")

    bp = draft_blueprint_from_text(intent)          # 失败 → BlueprintError 上抛
    skeleton = build_blueprint_prompt(bp, role_ref_hint, extra_ref_hints)

    must_keep = [bp["outfit"]["anatomy_constraint"]]
    must_keep += [str(n).strip() for n in bp.get("negative", []) if str(n).strip()]

    polished = _polish_prompt(skeleton, must_keep)
    return polished or skeleton


# ----------------------------------------------------------
# 对话式修订（预览迭代）
# ----------------------------------------------------------

_REVISE_SYSTEM = """你是资深 AI 生图提示词工程师。用户会给你一段当前生效的完整提示词和一条修改意见。
请只针对修改意见涉及的部分调整，输出修改后的完整提示词：
1. 必须逐字保留解剖硬约束与全部负面禁止项，不得改写、删减、弱化
2. 不得新增修改意见和当前提示词里都没有的角色、道具、场景
3. 保持提示词连贯、可直接生图；直接输出正文，不要标题、编号、Markdown 或解释
"""


def revise_prompt(current_prompt: str, feedback: str, must_keep: list[str] | None = None) -> str:
    """按用户意见修订提示词；任何异常或硬约束丢失都安全回退到当前提示词。

    must_keep 为 None 时用模块级默认基线（解剖硬约束 + 负面清单），
    但只校验「当前提示词里确实存在」的条目，避免基线文本与实际骨架措辞不一致导致永远失败。
    """
    current = str(current_prompt or "")
    if not current.strip():
        return current
    fb = str(feedback or "").strip()
    if not fb:
        return current

    if must_keep is None:
        base = [_DEFAULT_ANATOMY] + list(_DEFAULT_NEGATIVE)
        must_keep = [f for f in base if f and f in current]
    else:
        must_keep = [str(f) for f in must_keep if str(f).strip()]

    user_prompt = (
        f"当前提示词：\n{current}\n\n"
        f"用户的修改意见：{fb}\n\n"
        "请输出修改后的完整提示词。"
    )
    try:
        raw = ark_chat.call_ark_chat(
            system_prompt=_REVISE_SYSTEM,
            user_prompt=user_prompt,
            timeout=60,
        )
    except Exception:
        return current
    if not raw or not str(raw).strip():
        return current

    text = _strip_code_fence(raw)
    if not text:
        return current
    for frag in must_keep:
        if frag not in text:
            return current
    return text


# ----------------------------------------------------------
# 出图后视觉回看
# ----------------------------------------------------------

_REVIEW_SYSTEM = """你是梗图生成质量审核专家。请严格对照蓝图逐项检查成图，只依据视觉事实，不主观臆测。

硬性约束：
- 没看到的就直接标 ok=false 并 note 写明
- 不猜测"可能有"
- 只返回 JSON（不要 Markdown 代码块、不要解释）：

{
  "pass": true/false,
  "checks": [
    {"item": "检查项（与蓝图 anatomy_constraint / identity / props position / companions position / scene depth / style direction 对应）", "ok": true/false, "note": "简短备注，ok=true 时可为空"}
  ],
  "problems": ["汇总的问题列表（精简中文短语）"]
}
"""


def review_generated_image(image: Image.Image | None, blueprint: dict) -> dict:
    """多模态回看成图。

    - 坏图 / 坏 JSON 一律降级为 pass=false 且 problems 含原因，不抛异常
    - 返回 dict: {pass, checks, problems}
    """
    fallback = {"pass": False, "checks": [], "problems": ["回看未执行：输入或蓝图无效"]}
    if image is None:
        fallback["problems"] = ["回看未执行：成图为空"]
        return fallback

    try:
        bp = validate_blueprint(blueprint)
    except Exception as e:
        fallback["problems"] = [f"回看未执行：蓝图校验失败 {e}"]
        return fallback

    # 拼检查清单让模型按清单逐项看
    subj = bp["subject"]
    outfit = bp["outfit"]
    props = bp.get("props", [])
    comps = bp.get("companions", [])
    scene = bp.get("scene", {})
    style = bp["style"]
    negative = bp.get("negative", [])

    checklist_items = [
        f"主体识别特征完整（{subj.get('identity','')[:40]}）",
        f"解剖结构正确：{outfit['anatomy_constraint'][:60]}",
    ]
    for p in props:
        checklist_items.append(f"道具 {p.get('name','')} {'位置正确' + (f'（必须保留）' if p.get('must_keep') else '')}")
    for c in comps:
        checklist_items.append(f"同伴 {c.get('name','')} 位置{'-' + c.get('position','')[:30]} 比例正确")
    if scene.get("place"):
        checklist_items.append(f"场景有叙事与纵深（{scene['place'][:40]}），非空泛纯色背景")
    checklist_items.append(f"画风符合「{style['direction']}」要求，无 {'/'.join(style.get('avoid',[])) or '明显跑偏'}")

    user_lines = [
        "以下是本次成图的结构化蓝图与检查清单。请逐项对照图片，判断每项是否视觉事实成立。",
        "",
        f"画风方向：{style['direction']}",
        f"主体：{subj.get('name','')} - {subj.get('identity','')}",
        f"硬约束：{outfit['anatomy_constraint']}",
        f"负面：{';'.join(negative[:6])}",
        "",
        "逐项检查清单（全部满足才算 pass=true）：",
    ]
    for i, c in enumerate(checklist_items, 1):
        user_lines.append(f"  {i}. {c}")

    try:
        data_url = _pil_to_data_url(image)
    except Exception:
        fallback["problems"] = ["回看未执行：图片 data URL 转换失败"]
        return fallback

    raw = ark_chat.call_ark_chat(
        system_prompt=_REVIEW_SYSTEM,
        user_prompt="\n".join(user_lines),
        extra_user_content=[{"type": "image_url", "image_url": {"url": data_url}}],
        timeout=45,
    )
    if not raw:
        fallback["problems"] = ["回看未执行：多模态服务返回空"]
        return fallback

    parsed = ark_chat.extract_json(raw)
    if not isinstance(parsed, dict):
        fallback["problems"] = ["回看解析失败：AI 返回内容非 JSON"]
        return fallback

    # 整理成规范结构
    checks = parsed.get("checks") or []
    if not isinstance(checks, list):
        checks = []
    norm_checks = []
    for c in checks:
        if isinstance(c, dict):
            norm_checks.append({
                "item": str(c.get("item", "")).strip(),
                "ok": bool(c.get("ok", False)),
                "note": str(c.get("note", "")).strip(),
            })

    problems = parsed.get("problems") or []
    if not isinstance(problems, list):
        problems = []
    norm_problems = [str(p).strip() for p in problems if str(p).strip()]

    pass_flag = bool(parsed.get("pass", False))
    # 若 checks 里有任何 ok=false，也强制 pass=false（防 AI 自相矛盾）
    if any(not c.get("ok", True) for c in norm_checks):
        pass_flag = False

    return {"pass": pass_flag, "checks": norm_checks, "problems": norm_problems}
