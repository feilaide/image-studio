"""110 号：套图导演——把一句话 / 概念 / 梗卡拆成 2~4 张分镜。

边界：
- mock / 没注入 chat_fn 时只走确定性规则版，永不出网；
- 真调模型的路径只吃注入的 `chat_fn`，乱码/异常一律回退规则版；
- 只产分镜（title/visual/caption），不排计划、不出图、不写盘。
"""

from __future__ import annotations

import json
import re

from agent import researcher
from modules import ark_chat

SERIES_HINT_WORDS = (
    "组图", "一组", "套图", "几张", "九宫格", "图文", "多张", "系列图",
    "三张", "四张", "两张", "3张", "4张", "2张", "3 张", "4 张", "2 张",
)

SERIES_SYSTEM = """你是分镜导演：把一次创作拆成 2~4 张成套的图，只输出 JSON 数组，不要解释、不要代码块。
格式：[{"title":"封面","visual":"一句画面描述（主体/动作/构图/氛围，≤60 字）","caption":"一句字幕（≤14 字）"}]
规则：
- 2~4 张，每张画面必须不同，不能只是同一张改字；
- 第 1 张是封面：最抓眼、冲击力最强；最后一张收尾或金句；
- 给了梗要素卡时，要把 points 和 must_include 落进画面，字幕从 captions 里挑或改写；
- 整套风格统一、颜色与光线有呼应；
- 不出现真人明星、真实品牌 logo；
- 画面描述里不要要求模型画文字，字幕后期叠。"""

_NUM_WORDS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4}
_NUM_PATTERN = re.compile(r"([0-9一二两三四])\s*张")

# 113 号：对话里改第 N 张（第 N 张 + 字幕/重画）
SHOT_NUM_CN = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
SHOT_EDIT_REDRAW_WORDS = ("重画", "重做", "重新画", "重生成", "重新生成", "换一张", "再来一张")
SHOT_EDIT_CAPTION_WORDS = ("字幕", "配字", "文案", "标题")
_SHOT_REF = re.compile(r"第\s*([1-9一二三四五六七八九])\s*张")
_SHOT_TRIM = " ，,。；;：:、～~！!"
_CAPTION_SET = re.compile(r"(?:改成|改为|换成|变成|换为|写作|写为|写)[:：\s]*(.+)$")


def parse_shot_edit(text: str) -> dict | None:
    """「第 2 张字幕改成…」/「重画第 2 张…」→ {index, action, value}；不是改单张 → None。"""
    content = str(text or "")
    match = _SHOT_REF.search(content)
    if not match:
        return None

    token = match.group(1)
    index = int(token) if token.isdigit() else SHOT_NUM_CN.get(token, 0)
    if index <= 0:
        return None

    tail = content[match.end():].strip(_SHOT_TRIM)

    # 「字幕改成：重画后的新字幕」这种字幕内容里带「重画」→ 按字幕走（谁的关键词在前听谁的）；
    # 「重画第 2 张，字幕改成…」重画词在前 → 仍按重画走。
    redraw_at = min(
        (content.find(word) for word in SHOT_EDIT_REDRAW_WORDS if word in content),
        default=-1,
    )
    caption_at = min(
        (content.find(word) for word in SHOT_EDIT_CAPTION_WORDS if word in content),
        default=-1,
    )
    if redraw_at >= 0 and not (0 <= caption_at < redraw_at):
        for word in SHOT_EDIT_REDRAW_WORDS:
            tail = tail.replace(word, "")
        return {"index": index, "action": "redraw", "value": tail.strip(_SHOT_TRIM)}

    if caption_at >= 0:
        found = _CAPTION_SET.search(content)
        if found:
            value = found.group(1).strip().strip("“”\"'「」『』《》 ")
        else:
            value = tail
            for word in SHOT_EDIT_CAPTION_WORDS + ("改成", "改为", "换成", "变成", "换为", "写"):
                value = value.replace(word, "")
            value = value.strip(_SHOT_TRIM)
        value = value.strip(_SHOT_TRIM)
        return {"index": index, "action": "caption", "value": value}

    return None


def detect_shots(text: str) -> int:
    """用户要几张：明确说「三张/3张/两张」优先，只说了「组图/一组」按 3 张。"""
    content = str(text or "")
    match = _NUM_PATTERN.search(content)
    if match:
        token = match.group(1)
        count = int(token) if token.isdigit() else _NUM_WORDS.get(token, 0)
        if 2 <= count <= 4:
            return count
        return 0
    if any(word in content for word in SERIES_HINT_WORDS):
        return 3
    return 0


def _clip(text, limit: int) -> str:
    raw = " ".join(str(text or "").split())
    return raw if len(raw) <= limit else raw[:limit]


def _rule_shots(goal: str, count: int, concept: dict, lore: dict) -> list[dict]:
    """确定性规则版：封面 / 展开 / 反转 / 收尾。"""
    points = [str(item) for item in (lore.get("points") or []) if str(item).strip()]
    captions = [str(item) for item in (lore.get("captions") or []) if str(item).strip()]
    must = [str(item) for item in (lore.get("must_include") or []) if str(item).strip()]
    hook = str(concept.get("hook") or concept.get("title") or "").strip()
    visual0 = str(concept.get("visual") or "").strip()
    body = str(goal or "").strip()
    must_text = "、".join(must[:3])

    def pick(index: int, fallback: str) -> str:
        if captions:
            return captions[min(max(index, 0), len(captions) - 1)]
        return hook or fallback

    shots: list[dict] = [
        {
            "title": "封面",
            "visual": (visual0 or body) + "；封面构图，主体居中、冲击力最强",
            "caption": pick(0, body[:14]),
        },
        {
            "title": "展开",
            "visual": body
            + ("；重点：" + points[0] if points else "")
            + ("；画面要有：" + must_text if must else ""),
            "caption": pick(1, "展开说说"),
        },
        {
            "title": "反转",
            "visual": body + ("；重点：" + points[1] if len(points) > 1 else "；反差冲击"),
            "caption": pick(2, "这谁顶得住"),
        },
        {
            "title": "收尾",
            "visual": body + "；收尾定格，留互动感",
            "caption": pick(len(captions) - 1, "评论区见"),
        },
    ]
    result = []
    for shot in shots[:count]:
        result.append(
            {
                "title": _clip(shot["title"], 12),
                "visual": _clip(shot["visual"], 400),
                "caption": _clip(shot["caption"], 14),
            }
        )
    return result


def _extract_array(text) -> list:
    raw = str(text or "").strip()
    if not raw:
        return []
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw).strip()
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(raw[start : end + 1])
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _clean_shots(items: list, count: int) -> list[dict]:
    result: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        visual = _clip(item.get("visual"), 400)
        if not visual:
            continue
        result.append(
            {
                "title": _clip(item.get("title") or f"第 {len(result) + 1} 张", 12),
                "visual": visual,
                "caption": _clip(item.get("caption"), 14),
            }
        )
        if len(result) >= count:
            break
    return result


def make_shots(
    goal: str,
    *,
    count: int = 3,
    concept: dict | None = None,
    lore: dict | None = None,
    mock: bool = False,
    chat_fn=None,
) -> list[dict]:
    """goal + 概念 + 梗卡 → 2~4 张分镜（规则版确定性；真实模式可问模型）。

    mock 永不出网；真实模式没注入 chat_fn 时默认用方舟 chat，失败/乱码回退规则版。
    """
    count = max(2, min(4, int(count or 3)))
    goal_text = str(goal or "").strip()
    concept_data = dict(concept or {})
    lore_data = dict(lore or {})

    caller = chat_fn or (None if mock else ark_chat.call_ark_chat)
    if caller is not None:
        user = "\n".join(
            part
            for part in (
                f"用户需求：{goal_text}",
                (
                    "创意概念：《{}》—— {}；画面要点：{}".format(
                        concept_data.get("title", ""),
                        concept_data.get("hook", ""),
                        concept_data.get("visual", ""),
                    )
                    if concept_data
                    else ""
                ),
                researcher.format_card(lore_data) if lore_data else "",
                f"请给我 {count} 张分镜。",
            )
            if part
        )
        try:
            items = _clean_shots(_extract_array(caller(SERIES_SYSTEM, user)), count)
        except Exception:
            items = []
        if len(items) >= 2:
            if len(items) < count:
                fallback = _rule_shots(goal_text, count, concept_data, lore_data)
                items = items + fallback[len(items) :]
            return items[:count]

    return _rule_shots(goal_text, count, concept_data, lore_data)
