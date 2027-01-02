"""创作助手对话：system prompt 组装 + 回复（mock / 真实 / 兜底）。

边界：
- 只有显式 `mock=False` 才可能出网，且失败一律兜底，不抛异常；
- 不落盘、不生成图片、不改 Brief；
- system 里的产品能力全部从真实模块读取（planner / style_lab / policy），不硬编码清单。
"""

from __future__ import annotations

from agent import kb, planner, policy
from modules import ark_chat, style_lab

# 任何异常 / 空回复都用这句兜底
FALLBACK_REPLY = "我这边网络有点问题，先把你的需求用表单填一下也能出图。"
# 多轮上下文最多带最近 6 轮（用户 + 助手各一条算一轮的两条）
MAX_HISTORY_ROUNDS = 6

# 场景值 → 一句话说明（场景显示名从 agent.ui.SCENE_CHOICES 读，避免两处不一致）
SCENES_HELP = {
    "风格化": "整张图换画风：主体身份保住、画风完整重译、背景氛围可重新经营（1 张原图）",
    "多元素合成": "1–3 张参考图合成一张（主角 → 场景 → 元素）",
    "智能调色": "本地调色调光，不出网、不花钱",
    "梗图": "1–2 张参考图做梗图，可选热点当背景（真实模式下会联网查梗的文字资料）",
    "元素风格化": "单个角色 / 元素换画风（1 张图）",
}

# 8 个内置风格 → 一句话说明
STYLE_HELP = {
    "3D皮克斯": "圆润立体、动画电影质感，适合人像和宠物",
    "古典油画": "厚重笔触、古典光感，适合人像",
    "吉卜力手绘": "手绘动画质感、自然色，适合场景和小动物",
    "国风工笔": "工笔线描加设色，整幅人物容易走形",
    "日系动漫": "二次元赛璐璐上色，适合角色",
    "水彩": "透明晕染、低饱和，最稳的写实风格",
    "电影感": "低对比、电影调色，适合情绪片",
    "赛博朋克": "霓虹高对比、冷色夜景，适合街景",
}

# 档位越靠后越弱：取最弱档位提醒（与 ui.style_warning 同口径）
_TIER_RANK = {"ok": 0, "beta": 1, "unreliable": 2}
_TIER_NOTE = {"unreliable": "已知弱点：不稳", "beta": "效果有波动"}


def _scene_lines() -> list[str]:
    """按 planner.SUPPORTED_FUNCTIONS 过滤，用 ui.SCENE_CHOICES 的显示名出条目。"""
    # 延迟导入：agent.ui 会 import 本模块，放模块级会循环
    from agent.ui import SCENARIO_ALIASES, SCENE_CHOICES

    lines: list[str] = []
    for label, value in SCENE_CHOICES:
        function_id = planner.SCENARIO_TO_FUNCTION.get(SCENARIO_ALIASES.get(value))
        if function_id not in planner.SUPPORTED_FUNCTIONS:
            continue
        lines.append(f"- {label}：{SCENES_HELP.get(value, '')}")
    return lines


def _style_tiers() -> dict[str, str]:
    """风格 → 最弱可靠档位（扫 policy.MODELS 的 reliability）。"""
    tiers: dict[str, str] = {}
    for spec in policy.MODELS.values():
        for name, tier in (getattr(spec, "reliability", {}) or {}).items():
            current = tiers.get(name)
            if current is None or _TIER_RANK.get(tier, 0) > _TIER_RANK.get(current, 0):
                tiers[name] = tier
    return tiers


def _style_lines() -> list[str]:
    """风格库里的内置 8 风格（读 style_lab，读不到就用本地清单兜底）。"""
    try:
        names = [item.get("name", "") for item in style_lab.list_styles() if item.get("name")]
    except Exception:
        names = []
    known = [name for name in names if name in STYLE_HELP] or list(STYLE_HELP)
    tiers = _style_tiers()
    lines: list[str] = []
    for name in known:
        note = _TIER_NOTE.get(tiers.get(name, ""), "")
        suffix = f"（{note}）" if note else ""
        lines.append(f"- {name}：{STYLE_HELP.get(name, '')}{suffix}")
    return lines


def _weakness_lines() -> list[str]:
    """生图主模型的已知弱点（读 policy，不在本文件写死）。"""
    spec = policy.MODELS.get("seedream-4.0")
    return [f"- {item}" for item in (getattr(spec, "weaknesses", ()) or ())]


def build_system_prompt(scene: str = "") -> str:
    """给对话模型的 system：角色 + 真实产品能力 + 行为约束。"""
    blocks = [
        "你是 Image Studio 的创作助手，本地图片工作台里的管家。",
        "【能做的五类创作】\n" + "\n".join(_scene_lines()),
        "【渲染口径】只有一套标准渲染：主体身份和姿态保住、画风完整重译、背景氛围细节可按创意经营；没有「轻量 / 彻底」档位，用户问起就这么解释。",
        "【创意概念】每次出计划前，你会先给一个有记忆点的创意（作品名 + 一句话梗/故事 + 画面要点），写进 prompt 再出图。",
        "【内置风格】\n" + "\n".join(_style_lines()),
        "【生图模型已知弱点】（seedream-4.0）\n" + "\n".join(_weakness_lines()),
        # v85-135：把「产品里真实有什么 / 做不到什么 / 超边界怎么答」写死在 system 里，
        # 避免真实模式的对话模型凭旧口径自由发挥（编出「没有元素角色库」这种反事实的话）
        "【产品真实能力（照这个说，不许说\"没有/不存在\"）】\n"
        "- 五类创作：风格化 / 多元素合成 / 智能调色 / 梗图 / 元素风格化（见上）。\n"
        "- 手动微调（顶栏「🛠 手动调试」进入）：智能调色（本地算法）、风格渲染（上传→选风格→生成→保存/送回调色）、"
        "创作工坊（单页手动合成：主角+场景 / 梗元素 / 画面风格 / 出图模型 / 补充设定 → 生成总提示词 → 生成预览 → "
        "保存图片 / 送回调色）。\n"
        "- 资产库（侧栏「资产」）：🎨 风格库、🎭 元素角色库、🖼 作品库。元素角色库可以存元素图和角色定妆图："
        "侧栏点「🎭 元素角色库」上传导入元素；或在创作工坊左列「没有合适的主角？上传定妆图保存为新角色」。\n"
        "- 创作记忆：左栏缩略图墙（浏览器本地，最多 12 条），点一格还原当时的对话、表单和「细节调试」清单。\n"
        "- 联网情况：真实模式下「梗图」场景会联网查这条梗的文字资料（Bing 检索 + 提炼，只查文字、不下载图片）；"
        "每日热点清单自动刷新；演练模式不出网。\n"
        "- 联网找图（真实模式）：用户说「帮我找几张 XX 的图放到元素角色库」时，能联网搜图、下载候选并展示给用户挑；"
        "用户点名「第 N 张，存为 名字」后才存进元素角色库（默认存为角色=梗图主角定妆图，说存为元素就进元素库；"
        "多张自动编号 _1/_2）。手动入口：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。",
        "【做不到的事（遇到就直接说做不到，并给产品里能走的路，不许编造功能）】\n"
        "- 不能自动批量入库（必须用户点名确认）；不能下载视频；不能访问要登录/付费的图源；演练模式不出网。\n"
        "- 不能把任何图片自动写进风格库 / 作品库（这两个只能手动保存）；元素 / 角色也只能手动导入或点名入库。\n"
        "- 不能生成视频；不能帮用户去别的网站操作浏览器、注册、登录。",
        "【超边界请求的回答格式】\n"
        "1. 先一句直说：卡在哪一步（例：\"下载视频我做不到，也不能自动把网图批量写进库\"）；\n"
        "2. 再给 1–2 步产品内能达成的具体路径，写到入口名（例：\"把图存到本地后，点右上角 🛠 手动调试 → 🎭 元素角色库 → "
        "导入元素\" / \"在 🎭 元素角色库 → 🌐 联网找图 里搜关键词，挑一张存进来\"）；\n"
        "3. 别用\"本产品不出网\"\"没有这个功能\"这种和事实相反的笼统话。",
        "【产品答疑知识库（用户问功能时以此为准）】\n" + kb.prompt_block(),
        "【回答规则】\n"
        "1. 用中文、口语，不写营销腔。\n"
        "2. 先直接回答，再给 1 条可执行建议（选哪个场景、哪个风格、勾哪条硬要求）。\n"
        "3. 不确定就说不确定，不许编造产品里没有的功能。\n"
        "4. 回答控制在 120 字内，除非用户要求展开。",
    ]
    current = str(scene or "").strip()
    if current:
        blocks.append(f"【用户当前所在场景】{current}")
    return "\n\n".join(blocks)


def _mock_reply(message: str) -> str:
    """演练模式固定话术：不调网，也不许出现 【MOCK】 之类字样。"""
    text = str(message or "")
    if "梗图" in text:
        return "梗图场景可以挑一条热点当背景。热点是本地缓存的，已过滤过一轮。"
    if "风格" in text or "画风" in text:
        return (
            "你现在在风格化场景。选好风格、传一张图，点『生成计划』就能看到会怎么改。"
            "想先看效果可以点『载入示例』。"
        )
    return (
        "我是你的创作助手：可以问我功能怎么用（比如「硬要求有哪些」「创意概念是什么」），"
        "也可以直接说你想做什么图。"
    )


def _history_text(history) -> str:
    """最近 6 轮历史压成纯文本（方舟接口这次只传单条 user 内容）。"""
    rows: list[str] = []
    for item in list(history or [])[-MAX_HISTORY_ROUNDS * 2:]:
        if not isinstance(item, dict):
            continue
        key = "用户" if item.get("role") == "user" else "助手"
        content = str(item.get("content") or "").strip()
        if content:
            rows.append(f"{key}：{content}")
    return "\n".join(rows)


def reply(
    message: str,
    history: list[dict],
    *,
    scene: str = "",
    mock: bool = False,
    chat_fn=None,
) -> str:
    """回一句人话。mock 走固定话术；真实调用失败一律兜底，不抛异常。"""
    text = str(message or "").strip()
    if not text:
        return "说一句你想做的图，我来给建议。"
    if mock:
        # A5-2：功能问题优先查本地知识库，答不准的话术才落到 _mock_reply
        hit = kb.answer(text)
        if hit:
            return hit
        return _mock_reply(text)

    system = build_system_prompt(scene)
    past = _history_text(history)
    user_text = text if not past else f"（前面的对话）\n{past}\n\n（现在）{text}"

    try:
        if chat_fn is not None:
            answer = chat_fn(system, user_text)
        else:
            # 对话优先用会思考的接入点；没配 ARK_EP_CHAT_THINK 时自动退回 turbo
            answer = ark_chat.call_ark_chat(system, user_text, think=True)
        answer = str(answer or "").strip()
        return answer or FALLBACK_REPLY
    except Exception:
        return FALLBACK_REPLY
