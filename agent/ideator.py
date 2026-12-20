"""创意策划（Ideator）：给每次创作配一个「有记忆点的创意概念」。

边界：
- 纯文字调用（注入 chat_fn 或 ark_chat）；mock / 任何失败一律返回 {}，绝不阻断出图；
- 只产出 {title, hook, visual} 三个短字段，归一化后挂到 Brief.extra["concept"]；
- 不读图、不落盘、不生成图片。

99 号：用户反馈「赛博风格的狗没梗、没意义」——导演在解析意图的同一个 JSON 里先给创意，
规则路径（接话改风格 / 表单生成计划）没带上概念时，由这里补一次调用。
"""

from __future__ import annotations

from modules import ark_chat

MAX_TITLE = 14
MAX_HOOK = 44
MAX_VISUAL = 110

CONCEPT_SYSTEM = """你是 Image Studio 的创意总监。用户上传了一张图，并说了想怎么改。
你要为这次创作策划一个有记忆点、有传播力的创意概念，让成品不是「只换了画风」，而是一张有内容、有梗、有故事、有审美的作品。

只输出 JSON，不要解释、不要代码块。字段：
{"title":"作品名，6–12 字，有画面感、有记忆点",
 "hook":"一句话创意点（≤30 字）：这张图讲了个什么故事、什么梗、什么反差",
 "visual":"画面改造要点（≤80 字）：背景、道具、表情、动作、配饰、光线、氛围怎么改，要具体可画"}

规则：
1. 分场景定调：
   - 风格化 / 合成 / 元素：把「换个画风」升级成「有主题的作品」——给主体一个身份、一个场景、一个小故事或一个反差；
   - 梗图：钩子必须是大众秒懂的笑点、反差或网络梗，别硬拗；
   - 人物头像、写真、证件类：不出恶搞梗，创意放在光影、氛围、质感与风格元素的升级上（高级、体面，能直接当头像或壁纸）。
2. 有网感但不低俗：可用谐音、反差、拟人、打工人/学生党/宠物日常等共鸣点；不玩烂梗，不堆砌；
   不碰脏话、暴力、色情、政治、真人明星、真实品牌 logo。
3. 必须贴题：围绕用户给的主体（如柯基、猫、人物、风景）和所选风格，不要跑题。
4. visual 要能直接指导画面：说清加什么、放哪里、什么光、什么色调；
   不得要求改变主体的身份特征（五官、毛色），不要要求画面里出现文字或字幕。
5. 全部用中文；每个字段只写一行，不要换行。"""


def normalize_concept(data) -> dict:
    """洗成 {title, hook, visual} 三个短字符串；全空返回 {}。"""
    if not isinstance(data, dict):
        return {}
    title = " ".join(str(data.get("title") or "").split())[:MAX_TITLE]
    hook = " ".join(str(data.get("hook") or "").split())[:MAX_HOOK]
    visual = " ".join(str(data.get("visual") or "").split())[:MAX_VISUAL]
    if not title and not hook:
        return {}
    return {"title": title, "hook": hook, "visual": visual}


def build_user_prompt(
    text: str,
    *,
    style: str = "",
    scenario: str = "style",
    prev=None,
    has_image: bool = True,
) -> str:
    """给创意总监的 user 内容：用户原话 + 场景 + 风格 + 上一版概念（避免重复）。"""
    lines = [
        f"用户诉求：{str(text or '').strip()[:200]}",
        f"场景：{scenario or 'style'}",
        f"风格：{style or '未指定'}",
        f"参考图：{'有 1 张素材图' if has_image else '没有'}",
    ]
    previous = normalize_concept(prev) if isinstance(prev, dict) else {}
    if previous:
        lines.append(
            f"上一版创意：《{previous.get('title', '')}》—— {previous.get('hook', '')}"
            "（用户想换个方向，别重复这一版）"
        )
    lines.append("请直接输出 JSON。")
    return "\n".join(lines)


def make_concept(
    text: str,
    *,
    style: str = "",
    scenario: str = "style",
    prev=None,
    has_image: bool = True,
    chat_fn=None,
    mock: bool = False,
    think: bool = True,
) -> dict:
    """调一次对话模型要一个创意概念；mock / 失败 / 解析不了都返回 {}。"""
    if mock:
        return {}
    caller = chat_fn or ark_chat.call_ark_chat
    user = build_user_prompt(text, style=style, scenario=scenario, prev=prev, has_image=has_image)
    answer = None
    try:
        answer = caller(CONCEPT_SYSTEM, user, think=think)
    except TypeError:
        try:
            answer = caller(CONCEPT_SYSTEM, user)
        except Exception:
            return {}
    except Exception:
        return {}
    if not answer or str(answer).lstrip().startswith("【MOCK】"):
        return {}
    data = ark_chat.extract_json(str(answer))
    if not isinstance(data, dict):
        return {}
    return normalize_concept(data)