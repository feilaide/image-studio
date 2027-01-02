"""功能答疑知识库：对话里问「功能怎么用」时的唯一事实源（mock 直接答 / 真实模式喂给 system）。

边界：
- 只读常量 + 纯函数：不联网、不调模型、不写盘；
- 数字从真实模块/文件取（延迟 import / try 兜底），不写死两份；
- 不 import chat / ark_chat，避免循环。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from agent import policy

KB_ENTRIES = (
    {
        "id": "render",
        "q": "轻量和彻底怎么选？",
        "a": "现在不分档了：只有一套调好的「标准渲染」——主体身份、标志性特征和姿态保住，"
        "画风完整重译，背景、氛围和细节按画风重新经营。直接把图传上来、说想要什么风格就行。",
        "keywords": ("轻量", "彻底", "强度", "档位", "标准渲染", "渲染档", "区别"),
    },
    {
        "id": "concept",
        "q": "创意概念是什么？",
        "a": "每次出计划前，助手先给一个有记忆点的创意：作品名 + 一句话梗/故事 + 画面要点"
        "（比如给柯基编个小故事或反差），这段会写进 prompt 再出图，做出来的不只是换层画风。"
        "不满意直接说「换个创意」，风格不变、只重想一个。",
        "keywords": ("创意", "概念", "梗", "灵感", "换个创意", "想法", "主题", "故事"),
    },
    {
        "id": "hards",
        "q": "硬要求有哪些？",
        "a": "四条：不改脸（保留五官身份）、不加字（画面不出现文字）、保持构图（布局别动）、"
        "不出现多手多脚。勾上会写进 prompt，出图后的评审也按它逐条判，不合格会重试。",
        "keywords": ("硬要求", "不改脸", "不加字", "保持构图", "多手多脚", "硬约束"),
    },
    {
        "id": "dryrun",
        "q": "演练模式是什么？",
        "a": "勾着演练模式不花钱、不出网，只走一遍计划和流程，出的是占位图；"
        "取消勾选才会真调 Seedream 出图（¥{cost}/张）。"
        "（创作助手顶栏那枚「○ 演练模式」点一下就能切；配了模型 key 的机器默认就是真实模式。）",
        "keywords": ("演练", "不花钱", "不出网", "占位图"),
    },
    {
        "id": "budget",
        "q": "一次要花多少钱？",
        "a": "风格化 / 多元素合成 / 梗图 / 元素风格化都用 Seedream 4.0，¥{cost}/张；"
        "智能调色是本地算法，不花钱也不出网。计划里会写清张数、金额和时长上限，超了直接停。",
        "keywords": ("预算", "多少钱", "费用", "单价", "贵不贵", "收费", "花钱"),
    },
    {
        "id": "scenarios",
        "q": "都能做什么？",
        "a": "五类：风格化（整图换画风）、多元素合成（1–3 张参考图合成一张）、"
        "智能调色（本地，不出网不花钱）、梗图（1–2 张参考图＋可选热点背景）、"
        "元素风格化（单个角色/元素换画风）。",
        "keywords": (
            "哪些功能", "功能介绍", "能做什么", "什么功能", "五个场景",
            "五个功能", "五种", "场景有",
        ),
    },
    {
        "id": "styles",
        "q": "有哪些内置风格？",
        "a": "8 个内置：3D皮克斯、古典油画、吉卜力手绘、国风工笔、日系动漫、水彩、电影感、赛博朋克。"
        "水彩 / 古典油画 / 赛博朋克最稳，电影感有波动，国风工笔整幅人像不稳。",
        "keywords": (
            "风格库", "哪些风格", "什么风格", "哪个风格", "风格有", "风格推荐",
            "内置风格", "水彩", "古典油画", "3D皮克斯", "吉卜力", "日系动漫",
            "赛博朋克", "电影感",
        ),
    },
    {
        "id": "gongbi",
        "q": "国风工笔能做人像吗？",
        "a": "不建议整幅人像用国风工笔：模型对整幅工笔人像不可靠，容易走形。"
        "想要国风味可以改用「水彩」或「古典油画」并勾「不改脸」，或者只做单个元素（元素风格化）。",
        "keywords": ("工笔",),
    },
    {
        "id": "meme_hot",
        "q": "梗图和热点库怎么用？",
        "a": "梗图场景：传 1–2 张参考图，说一句要的梗或字，可选一条热点当背景；"
        "热点清单来自本地梗库 data/meme_db.json（{meme}，每天自动刷新）；"
        "真实模式还会联网查这条梗的文字资料（只查文字、不下图）。",
        "keywords": ("梗图", "热点", "热梗", "梗库", "表情包"),
    },
    {
        "id": "online",
        "q": "能联网吗？能帮我上网找图吗？",
        "a": "能联网搜图给候选（真实模式）：说「帮我找几张 XX 的图放到元素角色库」，"
        "你回「第 2 张，存为 XX」就入库，不会自动存。"
        "手动：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。",
        "keywords": (
            "联网", "上网", "搜图", "找图", "下载", "收集", "爬", "网图", "抓图",
            "网络图", "放到元素", "存到元素", "保存到元素", "元素角色库",
        ),
    },
    {
        "id": "assets",
        "q": "元素角色库 / 风格库 / 作品库在哪？怎么往里加图？",
        "a": "侧栏「资产」里有 🎨 风格库、🎭 元素角色库、🖼 作品库。加元素：点 🎭 元素角色库页上传导入；"
        "加角色：🛠 手动调试 → 创作工坊「没有合适的主角？上传定妆图保存为新角色」，"
        "做梗图时「主角」下拉可选；也能点 🌐 联网找图 自己搜。",
        "keywords": (
            "元素角色库", "元素库", "角色库", "资产库", "风格库", "作品库", "导入元素",
            "定妆图", "保存为新角色", "新角色", "加元素", "加角色",
        ),
    },
    {
        "id": "memory",
        "q": "创作记忆存在哪？",
        "a": "左侧图墙只记出过图的成品（最多 {memory} 条），存在浏览器本地 localStorage，"
        "只存图片路径和文字、不存图片二进制；点一格会还原当时的对话和表单，不重跑不扣钱；"
        "「＋ 新对话」不会清掉记忆。",
        "keywords": ("记忆", "图墙", "历史记录", "存哪", "保存记录"),
    },
    {
        "id": "tweak",
        "q": "出图后不满意怎么改？",
        "a": "出图后直接说一句就行：「再暖一点」「换成赛博朋克」「换个创意」；"
        "硬要求默认继承，说「可以加字了」才去掉。也能点「🎛 去手动微调」跳表单，"
        "或点左栏「细节调试」里的 🎨 风格、🖼 原图 跳过去。在手动页点右下角 ✦ 创作助手说一句也行。",
        "keywords": ("微调", "再暖", "不满意", "重出", "再改", "继续改", "怎么改"),
    },
    {
        "id": "review",
        "q": "评审 / 第 1 次通过是什么意思？",
        "a": "每次出图后会做一次评审：逐条核对硬要求，不合格会自动重试（在预算内）；"
        "「第 1 次通过」就是第一次生成就过了评审、没有重跑。",
        "keywords": ("评审", "通过", "重试", "不合格"),
    },
    {
        "id": "guided",
        "q": "首页那三个小按钮是什么？",
        "a": "那是三条体验脚本（做一张水彩头像 / 来张梗图 / 把这张图调成电影感）："
        "点一下会自动放好示例图、出计划、直接出图，并记一条创作记忆，适合第一次上手看全程。",
        "keywords": ("体验", "体验脚本", "示例", "小按钮"),
    },
    {
        "id": "models",
        "q": "用的什么模型？",
        "a": "生图用 Seedream 4.0（¥{cost}/张、最多 {refs} 张参考图、2K 输出），"
        "对话与意图解析用 GLM 5.3（方舟接入点）。Seedream 的已知弱点：整幅人物工笔不可靠、"
        "海报文字会残留、身份保持一般。",
        "keywords": (
            "什么模型", "哪个模型", "大模型", "glm", "seedream", "模型",
            "弱点", "上限", "能力", "文字残留", "身份保持",
        ),
    },
)

_NUMBER_DEFAULTS = {"cost": "0.12", "refs": "14", "memory": "12", "meme": "条数未读到"}


def normalize(text: str) -> str:
    """去首尾空白、全角转半角、去掉标点和空格（仅用于匹配，不改返回值）。"""
    raw = str(text or "").strip()
    folded = "".join(
        chr(ord(ch) - 0xFEE0) if 0xFF01 <= ord(ch) <= 0xFF5E else ch for ch in raw
    )
    return re.sub(r"[\s\W_]+", "", folded)


def _memory_limit() -> int:
    """创作记忆条数上限：延迟 import ui，避免 ui → chat → kb → ui 循环。"""
    try:
        from agent.ui import MEMORY_LIMIT

        return int(MEMORY_LIMIT)
    except Exception:
        return 12


def _meme_note() -> str:
    """本地梗库条数：读不到就不写数字（不抛异常）。"""
    try:
        path = Path(__file__).resolve().parent.parent / "data" / "meme_db.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list) and data:
            return f"当前 {len(data)} 条"
    except Exception:
        pass
    return _NUMBER_DEFAULTS["meme"]


def _values() -> dict:
    """答案里的数字：优先读真实模型规格，读不到用兜底值。"""
    spec = policy.MODELS.get("seedream-4.0")
    cost = getattr(spec, "unit_cost_cny", None)
    refs = getattr(spec, "max_refs", None)
    return {
        "cost": f"{float(cost):.2f}" if cost is not None else _NUMBER_DEFAULTS["cost"],
        "refs": str(refs) if refs is not None else _NUMBER_DEFAULTS["refs"],
        "memory": str(_memory_limit()),
        "meme": _meme_note(),
    }


def _render(text: str) -> str:
    try:
        return text.format(**_values())
    except Exception:
        return text


def answer(text: str) -> str | None:
    """按关键词打分找最匹配的一条；没命中返回 None（纯本地，不调模型）。"""
    query = normalize(text)
    if not query:
        return None
    best = None
    best_score = 0
    for entry in KB_ENTRIES:
        score = 0
        for word in entry["keywords"]:
            key = normalize(word)
            if key and key in query:
                score += len(key)
        if score > best_score:
            best, best_score = entry, score
    return _render(best["a"]) if best is not None else None


def prompt_block() -> str:
    """给 chat.build_system_prompt 的知识库文本：每条一行 + 一句禁编造。"""
    lines = [f"- 问：{entry['q']} 答：{_render(entry['a'])}" for entry in KB_ENTRIES]
    lines.append("不知道就说不知道，不许编造产品里没有的功能。")
    return "\n".join(lines)
