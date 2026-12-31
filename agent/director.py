"""A4-2 对话导演：一句话 → Intent（先 LLM 出 JSON，失败走规则兜底）。

边界：
- mock 下绝不出网，只走 §4.2 的规则表；
- LLM 返回的一切都做归一化（场景/风格/创意/硬要求只认枚举和短字段），归一化后仍不可用的字段退回规则；
- 不造 Brief、不出图、不写盘，只产出 Intent。

99 号：去掉「轻量/彻底」档位；create 时顺带产出一个创意概念（concept），
让成品有身份/场景/故事（或梗），而不是只换一层画风。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agent import ideator, series_director
from agent.brief import detect_aspect, normalize_aspect
from modules import ark_chat, style_lab

# §4.1 原文照抄：schema 写死枚举，模型才不会自由发挥（宽松 prompt 实测 26 秒且不可用）
INTENT_SYSTEM = """你是 Image Studio 的创作导演，只输出 JSON，不要解释、不要代码块。字段：
{"action":"create"或"ask",
"scenario":必须是 style/compose/color/meme/element/create 之一，问功能时留空串,
"style":内置风格名之一（3D皮克斯/古典油画/吉卜力手绘/国风工笔/日系动漫/水彩/电影感/赛博朋克），没提到就留空串,
"aspect":只能是空串或 1:1/4:3/3:4/16:9/9:16/3:2/2:3/21:9 之一（没提到留空串）,
"shots":0~4 的整数（用户说「一组/组图/套图/发某音图文/几张」→ 3；明确说几张就填几；没说留 0）,
"hards":数组，元素只能取 no_face_change/no_text/keep_composition/no_extra_limbs,
"goal":"一句可执行的中文描述",
"say":"回给用户的一句话",
"concept":{"route":"meme 或 aesthetic（scenario=meme 时必须 meme；只是要好看/壁纸/不带梗 → aesthetic）","title":"作品名，6–12 字，有记忆点","hook":"一句话创意点（≤30 字）：这张图讲了个什么故事、什么梗、什么反差","visual":"画面改造要点（≤80 字）：背景、道具、表情、配饰、光线、氛围怎么改，要具体可画","meme_source":"subject 或 hotspot 或 none","tone":"roast/cute/none（用户嫌这角色烦/恶心/超模/离谱/想吐槽想讽刺 → roast；要可爱/反差萌/别太严肃 → cute；其余 none）"}}
规则：
- action=create 时必须给 concept；action=ask 时 concept 给空对象 {}。
- hards 只在用户明确提到时才填，没提就填 []；goal 保留用户原话里的风格和限制。
- goal 必须保留用户原话里的作品名/角色名/技能名/梗名/名台词与具体画面要求原词（例：韩立、银月、名震天南、二五仔、灭霸、小浣熊、扎啤、诸葛青、火球、风绳、牢大、微仰拍），只做顺句，不得用「男性角色 / 银发少女 / 某个角色 / 修仙题材」等泛称替换；用户给的数量/画幅/字幕要求也写进 goal。
- scenario=meme → concept.route 必须是 meme，hook 必须是一句反差/笑点，visual 要写出反差怎么画（夸张表情/崩坏/前后对比/被欺负的处境…），不能只是耍帅；scenario 是 style/compose/color/element（带图改造）时不硬做梗，route=aesthetic。
- concept.visual 只写画面怎么改，不要和后面会附的梗要素卡冲突。
- 语气看 concept.tone：用户嫌这角色烦/恶心/超模/离谱、想吐槽想讽刺 → roast（画面要滑稽丑态，不是帅气海报）；要可爱/反差萌/别太严肃 → cute（清爽元气，不是坏笑偷瞄）；其余 none。
- aspect 只按用户明说的来：说竖图/竖屏但没给数字优先 3:4，说横图/横屏优先 16:9，明确说了数字比例以数字为准；没提就留空串。
- 用户要你从零创作/画一张/做张图，且没给参考图 → scenario=create（create 不需要参考图）。
- shots 只在用户要「一组/套图/多张」时才填：说「一组/组图/套图/发某音图文/几张」填 3，明确说几张就填几，根本没提就填 0。
- concept 要贴题、有网感：别只写「把 X 换成 Y 风格」，要给主体一个身份/场景/小故事或反差；头像写真类不出恶搞梗，把创意放在光影氛围质感上；不低俗、不涉政、不出现真人明星和真实品牌 logo、不要要求画面里出现文字。"""

ACTIONS = ("ask", "create", "tweak")
SCENARIO_VALUES = ("style", "compose", "color", "meme", "element", "create")
HARD_VALUES = ("no_face_change", "no_text", "keep_composition", "no_extra_limbs")
NEEDS_IMAGE = ("style", "compose", "element")
RENDER_MODE = "标准"

# §4.2 规则表：顺序即优先级
SCENARIO_WORDS = (
    ("style", ("风格", "画风", "改成", "变成", "渲染")),
    ("compose", ("合成", "融合", "拼", "组合")),
    ("color", ("调色", "色调", "亮一点", "暗一点", "饱和度")),
    ("meme", ("梗图", "梗", "表情包", "搞笑")),
    ("element", ("元素", "角色", "贴纸", "立绘")),
    # 106 号：从零画/做一张图；放在最后，「梗」仍然先命中 meme
    (
        "create",
        (
            "画一张", "画张", "画个", "帮我画", "做一张", "做张", "生成一张",
            "原创", "宣传图", "海报", "壁纸", "封面",
        ),
    ),
)
HARD_WORDS = (
    ("no_face_change", ("不改脸", "别变脸")),
    ("no_text", ("不加字", "不要文字")),
    ("keep_composition", ("保持构图", "别改构图")),
    ("no_extra_limbs", ("多手", "多脚")),
)
ASK_WORDS = ("怎么", "能不能", "区别", "为什么", "是什么", "吗？", "吗?", "？", "?")
CREATE_WORDS = ("画", "做", "生成", "来一张", "弄一张")

# A5-2：带风格名的纯问句（「国风工笔能做人像吗」「水彩怎么用」）不该被当成创作指令
QUESTION_HINTS = (
    "差在哪", "区别", "什么意思", "是什么", "怎么", "为什么", "能不能",
    "可以吗", "是否", "行不行", "好不好", "哪个", "哪些", "多少", "几张",
    "在哪", "吗", "呢", "？", "?",
)
CREATE_STRONG = (
    "做一张", "做张", "做一个", "做个", "画一张", "画个", "生成", "来一张",
    "来张", "弄一张", "帮我", "换成", "改成", "调成", "重出", "渲染成",
)

SAY_NEED_IMAGE = "我准备好了，先给我一张图就行。"
SAY_WITH_IMAGE = "我按「{style}」做，先给你看个计划。"
SAY_WITH_IMAGE_NO_STYLE = "我按你说的做，先给你看个计划。"


@dataclass(frozen=True)
class Intent:
    """一句话拆出来的意图；字段全部是 UI/规划器能直接吃的值。

    mode 固定为「标准」（99 号取消轻量/彻底）；concept 是创意概念（可为空）。
    """

    action: str
    scenario: str = ""
    style: str = ""
    aspect: str = ""
    # 110 号：0=单张；2~4=组图张数
    shots: int = 0
    mode: str = RENDER_MODE
    hards: tuple[str, ...] = ()
    goal: str = ""
    missing: tuple[str, ...] = ()
    say: str = ""
    concept: dict = field(default_factory=dict)
    # 118 号：用户原话（不被模型泛化），梗卡检索兜底用
    raw: str = ""

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "scenario": self.scenario,
            "style": self.style,
            "aspect": self.aspect,
            "shots": self.shots,
            "mode": self.mode,
            "hards": list(self.hards),
            "goal": self.goal,
            "missing": list(self.missing),
            "say": self.say,
            "concept": dict(self.concept or {}),
            "raw": self.raw,
        }


def _style_names() -> list[str]:
    try:
        return [str(item.get("name", "")) for item in style_lab.list_styles() if item.get("name")]
    except Exception:
        return []


def detect_style(text: str, names: list[str] | None = None) -> str:
    """在文本里找风格名，最长优先（「国风工笔」不会被「工笔」截胡）。"""
    content = str(text or "")
    pool = _style_names() if names is None else list(names)
    hits = [name for name in pool if name and name in content]
    return max(hits, key=len) if hits else ""


def detect_scenario(text: str) -> str:
    content = str(text or "")
    for scenario, keywords in SCENARIO_WORDS:
        if any(word in content for word in keywords):
            return scenario
    return ""


def detect_hards(text: str) -> tuple[str, ...]:
    content = str(text or "")
    return tuple(value for value, words in HARD_WORDS if any(word in content for word in words))


def _missing_for(scenario: str, has_input: bool) -> tuple[str, ...]:
    if scenario in NEEDS_IMAGE and not has_input:
        return ("参考图",)
    return ()


def _say_for(action: str, scenario: str, style: str, has_input: bool) -> str:
    if action != "create":
        return ""
    if scenario in NEEDS_IMAGE and not has_input:
        return SAY_NEED_IMAGE
    if style:
        return SAY_WITH_IMAGE.format(style=style)
    return SAY_WITH_IMAGE_NO_STYLE


# ----------------------------------------------------------------------
# 规则兜底（§4.2）
# ----------------------------------------------------------------------


def intent_from_rules(text: str, *, has_input: bool = False) -> Intent:
    raw = str(text or "").strip()
    scenario = detect_scenario(raw)
    style = detect_style(raw)
    ask_like = any(word in raw for word in ASK_WORDS)
    create_like = bool(style or scenario or any(word in raw for word in CREATE_WORDS))

    action = "create" if create_like else "ask"
    # 「风格怎么选」这类既不指风格也不给图的问句，按提问处理
    if action == "create" and ask_like and not style:
        action = "ask"
    # A5-2：带风格名的纯问句也按提问处理（没有「做一张/调成/来张」这类强创作动词）
    pure_question = any(hint in raw for hint in QUESTION_HINTS) and not any(
        verb in raw for verb in CREATE_STRONG
    )
    if action == "create" and pure_question:
        action = "ask"
    if action == "create" and not scenario:
        # 106 号：没图也能从零创作；有图按风格化处理
        scenario = "style" if has_input else "create"
    if action == "ask":
        scenario = ""
    hard = detect_hards(raw)

    return Intent(
        action=action,
        scenario=scenario,
        style=style,
        aspect=detect_aspect(raw),
        shots=series_director.detect_shots(raw),
        mode=RENDER_MODE,
        hards=hard,
        goal=raw[:120],
        missing=_missing_for(scenario, has_input) if action == "create" else (),
        say=_say_for(action, scenario, style, has_input),
        raw=raw[:500],
    )


# ----------------------------------------------------------------------
# LLM 路径（§4.1）+ 归一化
# ----------------------------------------------------------------------


def _call_llm(text: str, has_input: bool, chat_fn) -> str | None:
    user = f"用户说：{text}"
    if has_input:
        user += "\n（已经给了参考图）"
    try:
        return chat_fn(INTENT_SYSTEM, user, think=False)
    except TypeError:
        # 注入的 chat_fn 只吃两个位置参数时退回
        try:
            return chat_fn(INTENT_SYSTEM, user)
        except Exception:
            return None
    except Exception:
        return None


def _normalize_style(value: str, names: list[str]) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text in names:
        return text
    bare = re.sub(r"[（(][^)）]*[)）]", "", text).strip()
    return bare if bare in names else ""


def _normalize_hards(value) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    found: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text in HARD_VALUES and text not in found:
            found.append(text)
    return tuple(found)


NO_MEME_WORDS = ("不玩梗", "不要梗", "别玩梗", "正经", "唯美", "壁纸", "帅图", "别搞笑", "不要搞笑")


def _force_meme_route(concept: dict, scenario: str, raw: str) -> dict:
    """118 号：scenario=meme 时把 route 拉回 meme（用户明说不要梗则尊重）。"""
    if not isinstance(concept, dict) or not concept:
        return concept
    if scenario != "meme":
        return concept
    if not (concept.get("title") or concept.get("hook")):
        return concept
    if concept.get("route") == "meme":
        return concept
    text = str(raw or "")
    if any(word in text for word in NO_MEME_WORDS):
        return concept
    concept["route"] = "meme"
    if str(concept.get("meme_source") or "none") == "none":
        concept["meme_source"] = "subject"
    return concept


def intent_from_json(data: dict, text: str, *, has_input: bool = False) -> Intent:
    """把模型给的 JSON 洗成合法 Intent（模型偶尔仍会飘，这里逐字段收口）。"""
    raw = str(text or "").strip()
    names = _style_names()

    scenario = str(data.get("scenario") or "").strip()
    scenario = scenario if scenario in SCENARIO_VALUES else ""
    style = _normalize_style(data.get("style", ""), names)
    hards = _normalize_hards(data.get("hards"))
    goal = str(data.get("goal") or "").strip()[:120] or raw[:120]
    say = str(data.get("say") or "").strip()

    action = str(data.get("action") or "").strip()
    if action not in ACTIONS:
        action = "create" if (scenario or style) else "ask"
    if action == "create" and not scenario:
        # 106 号：模型没给场景时，有图按风格化、没图按自由创作兜底
        scenario = "style" if has_input else "create"
    if action == "create" and not scenario:
        action = "ask"
    if action == "ask":
        scenario = ""

    # 99 号：创意概念只在真的要创作时保留；调色是本地像素运算，不需要画面创意
    concept = {}
    if action == "create" and scenario != "color":
        concept = ideator.normalize_concept(data.get("concept"))
        # 118 号：梗图请求的路线必须是 meme（除非用户明说不要梗）
        _force_meme_route(concept, scenario, raw)

    missing = _missing_for(scenario, has_input) if action == "create" else ()
    try:
        parsed_shots = int(data.get("shots") or 0)
    except (TypeError, ValueError):
        parsed_shots = 0
    shots = parsed_shots if 2 <= parsed_shots <= 4 else series_director.detect_shots(raw)
    return Intent(
        action=action,
        scenario=scenario,
        style=style,
        aspect=normalize_aspect(str(data.get("aspect") or "")) or detect_aspect(raw),
        shots=shots,
        mode=RENDER_MODE,
        hards=hards,
        goal=goal,
        missing=missing,
        say=say or _say_for(action, scenario, style, has_input),
        concept=concept,
        raw=raw[:500],
    )


def parse_intent(
    text: str,
    history=(),
    *,
    has_input: bool = False,
    chat_fn=None,
    mock: bool = False,
) -> Intent:
    """先走 LLM 出 JSON，失败/乱码/超时走规则兜底。

    history 暂不进 prompt：§4.1 的 user 侧只喂当前一句（模型侧上下文由 chat.reply 负责）。
    """
    raw = str(text or "").strip()
    if not raw:
        return Intent(action="ask", goal="", say="")

    if not mock:
        caller = chat_fn or ark_chat.call_ark_chat
        answer = _call_llm(raw, has_input, caller)
        data = ark_chat.extract_json(answer) if answer else None
        if isinstance(data, dict):
            return intent_from_json(data, raw, has_input=has_input)
    return intent_from_rules(raw, has_input=has_input)
