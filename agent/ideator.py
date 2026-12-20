"""创意策划（Ideator）：先定「创作路线」，再给每次创作配一个有记忆点的概念。

边界：
- 纯文字调用（注入 chat_fn 或 ark_chat）；mock / 任何失败一律返回 {}，绝不阻断出图；
- 概念六字段 {route, title, hook, visual, meme_source, swap_hint}，归一化后挂到 Brief.extra["concept"]；
- 只评概念、不评画；不读图（读图是 scout.read_subject）、不落盘、不生成图片。

100 号：用户反馈「普通柯基硬做赛博梗 = 一堆破烂」——根因是不读图、不管主体有没有戏。
这里先定路线（美感 / 梗 / 建议换图），再写概念；普通端正的主体不许硬做梗。
"""

from __future__ import annotations

from modules import ark_chat

MAX_TITLE = 14
MAX_HOOK = 44
MAX_VISUAL = 110
MAX_SWAP_HINT = 60
MAX_ISSUE = 40
MAX_ISSUES = 3

ROUTES = ("aesthetic", "meme", "swap")
MEME_SOURCES = ("subject", "hotspot")

# 101 号：用户原话里出现这些词，就算「点名要梗」（对话与自动创作共用一份）
WANTS_MEME_WORDS = ("梗", "搞笑", "逗", "表情包", "段子", "反差", "沙雕", "整活")

DEFAULT_SWAP_HINT = (
    "这张图的主体太普通，硬做梗只会堆道具；建议换一张更有戏的图，或改走美感大片。"
)

CONCEPT_SYSTEM = """你是 Image Studio 的创意总监。用户上传了一张图，并说了想怎么改；有时还会附上「画面要素卡」（看图得到的客观描述）。
你要先定创作路线，再给一个有记忆点、能落地的创意概念，让成品不是「只换了画风」，而是有内容、有审美的作品。

第一步：先定路线 route（三选一）
- aesthetic（美感大片）：主体普通/端正/证件照感、用户没点名要梗，或风格本身偏高级感（古典油画、电影感、国风、吉卜力…）→ 做正常、体面、好看的作品；
  hook 写立意/氛围/故事，不是硬编笑话。
- meme（反差梗）：必须同时满足 ① 用户点名要梗或场景是梗图；② 主体自身有梗潜质（要素卡 meme_potential 为 high，或 mid 但 traits 里确有可当梗的点）；
  ③ 梗一句话说得清，且来自主体自身特质或热梗库。
- swap（建议换图）：用户点名要梗，但要素卡判定 meme_potential = low（又普通又没戏）→ 不要硬做：title/hook/visual 留空，只写 swap_hint。

硬规则：
1. 主体普通正经 ≠ 有梗。普通端正的宠物照、自拍、证件照、风景 → 不许走 meme；用户点名要梗时走 swap 或 aesthetic，不许硬做。
2. 反差的来源是主体自身的特质（短腿柯基、橘猫、哈士奇、打工人/学生党共鸣…），不是往画面里塞无关道具。
3. 画面预算（治堆砌）：visual 里最多 1 个主角梗 + 最多 2 个道具/元素；禁止「机械臂 + 易拉罐 + 全息屏 + 工牌 + 雨夜 + 霓虹」这种赛博全家桶。
4. 美感大片的 visual 只经营场景、光影、材质、氛围、构图，不写搞笑道具。
5. 梗图路线（meme）：hook 必须是一句能说清、大众秒懂的笑点/反差；有热梗且气质不冲突时优先用它并填 meme_source=hotspot，否则用主体自身特质填 subject。
6. 人物头像、写真、证件类：不出恶搞梗，创意放在光影、氛围、质感与风格元素上。
7. 有网感但不低俗：不碰脏话、暴力、色情、政治、真人明星、真实品牌 logo；画面里不要文字；不改主体身份特征（五官、毛色）。
8. 全部用中文、每个字段只写一行；只输出 JSON，不要解释、不要代码块。

输出（6 个 key 必须齐全）：
{"route":"aesthetic | meme | swap",
 "title":"作品名，6–12 字，有画面感；swap 路线留空",
 "hook":"一句话创意点（≤30 字）；swap 路线留空",
 "visual":"画面改造要点（≤80 字），具体可画；swap 路线留空",
 "meme_source":"subject | hotspot | none",
 "swap_hint":"只在 swap 路线写：为什么 + 建议（≤60 字）"}"""

CONCEPT_REVIEW_SYSTEM = """你是创意总监的审稿人，只评概念、不评画。
只输出 JSON，不要解释、不要代码块。字段：
{"score":1-5 的整数（3 分及以上视为基本可用）,
 "issues":["一句话问题，最多 3 条，每条 ≤40 字"]}

评分只看：
1. 贴不贴主体（是不是随便一个套路 / 道具堆）；
2. 有没有堆砌（道具超过 2 个、或塞了一堆不相关的赛博/科幻元素 → 扣分）；
3. 梗是否说得清、是否来自主体自身或热梗（meme 路线）；
4. 美感路线是否体面好看、不土不油；
5. 与风格、与用户诉求是否一致。
没有问题就给高分、issues 给空数组。"""


def _clean(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _string_list(value, *, limit: int = MAX_ISSUES, chars: int = MAX_ISSUE) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        return []
    cleaned: list[str] = []
    for item in items:
        text = _clean(item, chars)
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def normalize_concept(data) -> dict:
    """洗成六字段；全空（非 swap）返回 {}。swap 路线永远返回带默认建议的 dict。"""
    if not isinstance(data, dict):
        return {}

    route = _clean(data.get("route"), 12).lower()
    if route not in ROUTES:
        route = "aesthetic"
    title = _clean(data.get("title"), MAX_TITLE)
    hook = _clean(data.get("hook"), MAX_HOOK)
    visual = _clean(data.get("visual"), MAX_VISUAL)
    swap_hint = _clean(data.get("swap_hint"), MAX_SWAP_HINT)
    meme_source = _clean(data.get("meme_source"), 12).lower()

    if route == "swap":
        return {
            "route": "swap",
            "title": "",
            "hook": "",
            "visual": "",
            "meme_source": "none",
            "swap_hint": swap_hint or DEFAULT_SWAP_HINT,
        }

    if route == "meme":
        if not title and not hook:
            # 梗路线却连标题/钩子都没有 → 降级成美感大片（不硬做）
            route = "aesthetic"
        elif meme_source not in MEME_SOURCES:
            meme_source = "subject"

    if route == "aesthetic":
        meme_source = "none"
        swap_hint = ""
        if not title and not hook:
            return {}

    return {
        "route": route,
        "title": title,
        "hook": hook,
        "visual": visual,
        "meme_source": meme_source,
        "swap_hint": "",
    }


def _subject_line(subject) -> str:
    if not isinstance(subject, dict) or not subject:
        return "画面要素卡：未提供（无法判断主体气质，按保守处理：route 优先 aesthetic，不硬做梗）"
    traits = "、".join([str(item) for item in (subject.get("traits") or [])]) or "无"
    return (
        "画面要素卡（先看图再定路线）："
        f"主体={subject.get('subject', '')}；"
        f"自身特质={traits}；"
        f"气质={subject.get('vibe', '')}；"
        f"梗潜质={subject.get('meme_potential', 'mid')}；"
        f"美观潜质={subject.get('aesthetic_potential', 'mid')}；"
        f"依据={subject.get('why', '')}"
    )


def _hotspot_line(hotspot) -> str:
    if not isinstance(hotspot, dict) or not hotspot:
        return "可借力的热梗：无"
    labels = (("event", "热点"), ("meme_point", "梗点"), ("scene", "场景"), ("role", "角色"))
    parts = [
        f"{label}={_clean(hotspot.get(key), 60)}"
        for key, label in labels
        if _clean(hotspot.get(key), 60)
    ]
    return f"可借力的热梗：{'；'.join(parts)[:200] or '无'}"


def build_user_prompt(
    text: str,
    *,
    style: str = "",
    scenario: str = "style",
    prev=None,
    has_image: bool = True,
    subject=None,
    hotspot=None,
    wants_meme: bool = False,
    issues=None,
) -> str:
    """给创意总监的 user 内容：诉求 + 场景 + 风格 + 参考图 + 要素卡 + 热梗 + 上一版问题。"""
    lines = [
        f"用户诉求：{str(text or '').strip()[:200]}",
        f"场景：{scenario or 'style'}",
        f"风格：{style or '未指定'}",
        f"参考图：{'有 1 张素材图' if has_image else '没有'}",
        _subject_line(subject),
        f"用户是否点名要梗：{'是' if wants_meme else '否'}",
        _hotspot_line(hotspot),
    ]
    previous = normalize_concept(prev) if isinstance(prev, dict) else {}
    if previous:
        lines.append(
            f"上一版创意：《{previous.get('title', '')}》—— {previous.get('hook', '')}"
            "（用户想换个方向，别重复这一版）"
        )
    cleaned_issues = _string_list(issues, limit=5, chars=60)
    if cleaned_issues:
        lines.append(f"上一版被指出的问题：{'；'.join(cleaned_issues)}（重写时逐条改掉）")
    lines.append("请直接输出 JSON。")
    return "\n".join(lines)


def _call_with_think(caller, system: str, user: str, think: bool):
    """兼容只接受两个位置参数的 fake / 老实现。"""
    try:
        return caller(system, user, think=think)
    except TypeError:
        return caller(system, user)


def make_concept(
    text: str,
    *,
    style: str = "",
    scenario: str = "style",
    prev=None,
    has_image: bool = True,
    subject=None,
    hotspot=None,
    wants_meme: bool = False,
    issues=None,
    chat_fn=None,
    mock: bool = False,
    think: bool = True,
) -> dict:
    """调一次对话模型要一个概念；mock / 失败 / 解析不了都返回 {}。"""
    if mock:
        return {}
    caller = chat_fn or ark_chat.call_ark_chat
    user = build_user_prompt(
        text,
        style=style,
        scenario=scenario,
        prev=prev,
        has_image=has_image,
        subject=subject,
        hotspot=hotspot,
        wants_meme=wants_meme,
        issues=issues,
    )
    try:
        answer = _call_with_think(caller, CONCEPT_SYSTEM, user, think)
    except Exception:
        return {}
    if not answer or str(answer).lstrip().startswith("【MOCK】"):
        return {}
    data = ark_chat.extract_json(str(answer))
    if not isinstance(data, dict):
        return {}
    return normalize_concept(data)


def review_concept(
    concept,
    *,
    subject=None,
    style: str = "",
    wants_meme: bool = False,
    chat_fn=None,
    mock: bool = False,
) -> tuple[int, list[str]]:
    """出图前先评概念（便宜、think=False）；mock / 失败 / 空概念一律 (5, []) 不阻断。"""
    if mock or not isinstance(concept, dict) or not concept:
        return 5, []
    caller = chat_fn or ark_chat.call_ark_chat
    lines = [
        f"概念：{concept}",
        _subject_line(subject),
        f"风格：{style or '未指定'}",
        f"用户是否点名要梗：{'是' if wants_meme else '否'}",
        "请只输出 JSON。",
    ]
    try:
        answer = _call_with_think(caller, CONCEPT_REVIEW_SYSTEM, "\n".join(lines), False)
    except Exception:
        return 5, []
    if not answer or str(answer).lstrip().startswith("【MOCK】"):
        return 5, []
    data = ark_chat.extract_json(str(answer))
    if not isinstance(data, dict):
        return 5, []
    try:
        score = int(float(data.get("score")))
    except (TypeError, ValueError):
        return 5, []
    score = max(1, min(5, score))
    return score, _string_list(data.get("issues"))
