"""评审器（Critic）：本地体检 → 看图评分 → 重试建议。

边界：
- 本地体检零成本，永远先跑，复用 agent.tools.image_health；
- 画面评审走 gateway.chat 的 review.image，mock 模式不冒充评审；
- 不写执行器、不接 UI、不落盘。
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image

from agent import tools
from agent.brief import brief_summary
from agent.contracts import Brief
from modules import gateway


class CriticError(Exception):
    """评审器异常，消息为中文。"""


WEIGHTS = {"subject": 0.30, "style": 0.25, "clean": 0.20, "composition": 0.15, "intent": 0.10}
PASS_LINE = 3.5

HARD_LABELS = {
    "no_face_change": "不改脸",
    "no_text": "不加字",
    "keep_composition": "保持构图",
    "no_extra_limbs": "不出现多手多脚",
    "element_complete": "元素完整",
    "blank": "空白图",
    "too_small": "尺寸过小",
    "unreadable": "图片无法读取",
}

RUBRIC_LINES = (
    "- subject（主体一致，权重 0.30）：5=脸/身份/姿势/构图都保住；3=轻微漂移，能认；1=换脸、换人、主体丢失",
    "- style（风格达成，权重 0.25）：5=一眼是目标画风，笔触/材质对；3=有风格但混，像滤镜；1=几乎没变或串风格",
    "- clean（画面干净，权重 0.20）：5=无文字、无多手多脚、无脏边；3=少量瑕疵，可裁；1=文字/肢体/结构明显崩",
    "- composition（构图可用，权重 0.15）：5=可直接当成品；3=裁一下能用；1=构图散了，不可用",
    "- intent（意图符合，权重 0.10）：5=完全按 brief；3=大方向对，细节偏；1=做错方向",
)

SYSTEM_PROMPT = (
    "你是严格的画面评审员，按五维评分检查生成图是否满足用户要求。"
    "只输出 JSON，不输出任何解释、前后缀或 Markdown 代码块。"
)

MAX_SIDE = 1280
JPEG_QUALITY = 85


@dataclass
class CriticVerdict:
    """一次评审的结论。score 为 None 表示没做加权评分（本地/mock）。"""

    passed: bool = False
    score: float | None = None
    hard_fails: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    method: str = "local"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "CriticVerdict":
        payload = dict(data or {})
        for key in ("hard_fails", "reasons", "suggestions"):
            if not isinstance(payload.get(key), list):
                payload[key] = []
        if not isinstance(payload.get("details"), dict):
            payload["details"] = {}
        payload.setdefault("passed", False)
        payload.setdefault("score", None)
        payload.setdefault("method", "local")
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in payload.items() if k in allowed})


# ----------------------------------------------------------------------
# 本地体检
# ----------------------------------------------------------------------


def local_check(image_path: str | Path) -> dict:
    """本地体检：能不能打开、是不是空白/太小。不抛异常。"""
    path = Path(image_path)
    result: dict = {"ok": False, "width": 0, "height": 0, "hard_fails": [], "notes": []}

    if not path.is_file():
        result["hard_fails"] = ["unreadable"]
        result["notes"] = [f"文件不存在：{path.name}"]
        return result

    try:
        with Image.open(path) as image:
            img = image.convert("RGB")
    except Exception as exc:
        result["hard_fails"] = ["unreadable"]
        result["notes"] = [f"图片无法读取：{exc}"]
        return result

    result["width"], result["height"] = int(img.width), int(img.height)
    try:
        health = tools.image_health(img)
    except Exception as exc:
        result["hard_fails"] = ["unreadable"]
        result["notes"] = [f"本地体检失败：{exc}"]
        return result

    result["width"] = int(health.get("w", result["width"]) or 0)
    result["height"] = int(health.get("h", result["height"]) or 0)

    if health.get("ok"):
        result["ok"] = True
        result["notes"] = [
            f"尺寸 {result['width']}×{result['height']}，亮度 {health.get('mean', 0)}，"
            f"方差 {health.get('std', 0)}"
        ]
        return result

    reason = str(health.get("reason", "") or "本地体检未通过")
    if "太小" in reason:
        result["hard_fails"] = ["too_small"]
    elif "纯色" in reason or "空白" in reason:
        result["hard_fails"] = ["blank"]
    else:
        result["hard_fails"] = ["unreadable"]
    result["notes"] = [reason]
    return result


# ----------------------------------------------------------------------
# 解析模型输出
# ----------------------------------------------------------------------


def _strip_fence(text: str) -> str:
    """去掉 ```json / ``` 围栏，取包含 JSON 的最大片段。"""
    if "```" not in text:
        return text
    chunks = [chunk for chunk in text.split("```") if "{" in chunk and "}" in chunk]
    return max(chunks, key=len) if chunks else text


def _string_list(value, limit: int = 3) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
        if len(result) >= limit:
            break
    return result


def parse_verdict(text: str) -> CriticVerdict:
    """解析模型返回的 JSON 评审结果；不合法抛 CriticError。"""
    raw = str(text or "").strip()
    if not raw:
        raise CriticError("评审返回为空")

    body = _strip_fence(raw)
    start, end = body.find("{"), body.rfind("}")
    if start == -1 or end <= start:
        raise CriticError("评审返回里找不到 JSON 对象")

    try:
        data = json.loads(body[start : end + 1])
    except Exception as exc:
        raise CriticError(f"评审 JSON 无法解析：{exc}") from None
    if not isinstance(data, dict):
        raise CriticError("评审 JSON 不是对象")

    scores_raw = data.get("scores")
    if not isinstance(scores_raw, dict):
        raise CriticError("评审 JSON 缺 scores 字段")

    missing = [key for key in WEIGHTS if key not in scores_raw]
    if missing:
        raise CriticError("评审 JSON 缺维度：" + "、".join(missing))

    scores: dict[str, float] = {}
    for key in WEIGHTS:
        value = scores_raw.get(key)
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise CriticError(f"评审分数不是数字：{key}={value!r}") from None
        if not (1 <= number <= 5):
            raise CriticError(f"评审分数超出 1–5：{key}={value!r}")
        scores[key] = round(number, 2)

    hard_raw = data.get("hard_fails")
    if hard_raw is None:
        hard_raw = []
    if not isinstance(hard_raw, list):
        raise CriticError("评审 JSON 的 hard_fails 不是列表")
    hard_fails: list[str] = []
    for item in hard_raw:
        if isinstance(item, str) and item.strip() and item.strip() not in hard_fails:
            # 未知值原样保留：宁可判失败，也不静默丢弃
            hard_fails.append(item.strip())

    score = round(sum(scores[key] * WEIGHTS[key] for key in WEIGHTS), 2)
    reasons = _string_list(data.get("reasons"))
    suggestions = _string_list(data.get("suggestions"))
    if score < PASS_LINE:
        reasons.append(f"加权分 {score:.2f} 低于通过线 {PASS_LINE}")

    return CriticVerdict(
        passed=score >= PASS_LINE and not hard_fails,
        score=score,
        hard_fails=hard_fails,
        reasons=reasons,
        suggestions=suggestions,
        details={"scores": scores, "raw": raw[:2000]},
        method="vlm",
    )


# ----------------------------------------------------------------------
# 看图评审
# ----------------------------------------------------------------------


def _image_data_url(image_path: str | Path) -> str:
    """缩到最长边 ≤1280 的 JPEG，再转 data URL，控制请求体积。"""
    path = Path(image_path)
    try:
        with Image.open(path) as image:
            img = image.convert("RGB")
    except Exception as exc:
        raise CriticError(f"输入图无法读取：{exc}") from None

    longest = max(img.size)
    if longest > MAX_SIDE:
        ratio = MAX_SIDE / float(longest)
        img = img.resize(
            (max(1, int(img.width * ratio)), max(1, int(img.height * ratio))),
            Image.LANCZOS,
        )
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _lore(brief) -> dict:
    """112 号：取 brief.extra["lore"] 梗要素卡（缺/空壳 → {}）。"""
    extra = getattr(brief, "extra", {}) or {}
    lore = extra.get("lore") if isinstance(extra, dict) else None
    if not isinstance(lore, dict):
        return {}
    data = {
        "title": str(lore.get("title") or "").strip(),
        "gist": str(lore.get("gist") or "").strip(),
        "points": [str(x).strip() for x in (lore.get("points") or []) if str(x).strip()],
        "must_include": [
            str(x).strip() for x in (lore.get("must_include") or []) if str(x).strip()
        ],
        "captions": [str(x).strip() for x in (lore.get("captions") or []) if str(x).strip()],
    }
    if not any(data.values()):
        return {}
    return data


def _shot(brief) -> dict:
    """112 号：组图逐张评审时 brief.extra["shot"] 里带的本张分镜（没有/空 → {}）。"""
    extra = getattr(brief, "extra", {}) or {}
    shot = extra.get("shot") if isinstance(extra, dict) else None
    if not isinstance(shot, dict):
        return {}
    try:
        index = int(shot.get("index") or 0)
        total = int(shot.get("total") or 0)
    except (TypeError, ValueError):
        index, total = 0, 0
    data = {
        "index": index,
        "total": total,
        "title": str(shot.get("title") or "").strip(),
        "visual": str(shot.get("visual") or "").strip(),
        "caption": str(shot.get("caption") or "").strip(),
    }
    if not (data["index"] or data["title"] or data["visual"]):
        return {}
    return data


def build_review_messages(brief: Brief, image_path: str | Path) -> tuple[str, str, list]:
    """拼评审消息：system、user、附图。"""
    labels = [f"{HARD_LABELS.get(item, item)}（{item}）" for item in brief.hard_requirements]
    hard_text = "、".join(labels) if labels else "无"
    # 99 号：取消轻量/彻底 → 评审只按单一「标准渲染」口径：主体保真 + 画风重译 + 背景氛围可经营
    lines = [
        f"任务：{brief_summary(brief)}",
        f"用户目标：{brief.goal or brief.extra.get('raw', '')}",
        f"硬要求：{hard_text}",
    ]
    concept = (brief.extra or {}).get("concept") if isinstance(brief.extra, dict) else None
    if isinstance(concept, dict) and (concept.get("title") or concept.get("hook") or concept.get("visual")):
        lines.append(
            f"创意概念：《{concept.get('title', '')}》—— {concept.get('hook', '')}；"
            f"画面要点：{concept.get('visual', '')}"
        )
        # 101 号：按创作路线补一句评审口径（老概念没有 route，不加）
        route = str(concept.get("route") or "")
        if route == "meme":
            lines.append(
                "路线：反差梗——评审时看「梗有没有落地、主体有没有被道具盖住」"
            )
        elif route == "aesthetic":
            lines.append(
                "路线：美感大片——评审时看「质感、光影、构图是否高级，别堆无关道具」"
            )
    # 107 号：后期叠的字属于预期内容，别当成画面文字瑕疵
    shot = _shot(brief)
    if shot:
        where = f"第 {shot['index']}/{shot['total']} 张"
        title = f"「{shot['title']}」" if shot["title"] else ""
        lines.append(f"本张是组图中的{where}{title}：本张要画的是——{shot['visual']}")
        lines.append(
            "组图评审口径：只评这一张——按「本张要画的是什么」和本张字幕评画面是否成立、"
            "风格是否统一、能不能看懂在讲什么；整组的梗由各张分镜 + 字幕分担，"
            "不要要求所有梗要素都出现在同一张里。"
        )
    lore = _lore(brief)
    if lore:
        head = f"梗要素卡：《{lore['title']}》" if lore["title"] else "梗要素卡"
        if lore["gist"]:
            head += f"—— {lore['gist']}"
        lines.append(head)
        if lore["points"]:
            lines.append("梗要点：" + "；".join(lore["points"][:2]))
        if lore["must_include"]:
            lines.append("画面要有：" + "、".join(lore["must_include"][:4]))
            # 119 号：逐项核对，别只看整体像不像（缺项只扣 intent，不进 hard_fails）
            lines.append(
                "逐项核对「画面要有」：把上面每一项在画面里逐一找一遍，不要只看整体像不像——\n"
                "- 缺任意一项（写了但没画出来 / 画成了别的形态）→ intent 最多 3 分，"
                "reasons 里必须写「缺：<项名>」；\n"
                "- 全部出现且画得清楚 → intent 可给 4~5 分。"
            )
        if lore["captions"]:
            lines.append("字幕备选：" + " / ".join(lore["captions"][:3]))
        if shot:
            lines.append(
                "梗落地口径（组图）：看本张有没有把梗的至少 1 个主要元素画出来、能不能联想到这个梗；"
                "一个都没有、也看不出梗 → intent 只能给 1~2 分，reasons 点名缺了哪个元素，"
                "suggestions 写下一轮本张怎么补；梗落地且画面过得去 → intent 给 4~5 分。"
            )
        else:
            lines.append(
                "梗落地口径：这张图的核心是「梗」——先看「画面要有」里出现了几个（一半以上才算落地），"
                "再看画面能不能让人一眼联想到这个梗、和字幕是否互补；梗完全没落地 → intent 只能给 1~2 分，"
                "reasons 点名缺了哪个元素，suggestions 写下一轮怎么补；"
                "梗落地且画面过得去 → intent 给 4~5 分。"
            )
    caption = str(getattr(brief, "caption", "") or "").strip()
    # 119 号：组图逐张评审时字幕也可能只挂在 shot 分镜上，两处都看
    if not caption and shot:
        caption = str(shot.get("caption") or "").strip()
    if caption:
        lines.append(
            f"后期字幕：成品上的字幕「{caption}」是后期叠加的，属于预期内容——"
            "不要把它当画面文字瑕疵，clean 维度不要因此扣分；重点看字幕和画面是否互补。"
        )
        lines.append(
            f"字幕一致性：成品字幕「{caption}」——先判断画面能不能直接对上这句话 / 这个梗：\n"
            "- 对不上（字幕说 A、画面在演 B，或画面和这句梗毫无关系）→ intent 最多 2 分，"
            "reasons 第一句写「字幕与画面错位：…」；\n"
            "- 对得上（画面就是这句梗，或画面与字幕互补）→ 不扣分。"
        )
    # 121 号：语气轨（roast 讽刺 / cute 可爱反差），none 不加
    tone = ""
    if isinstance(brief.extra, dict):
        tone = str(brief.extra.get("tone") or "").strip().lower()
    if tone == "roast":
        lines.append(
            "吐槽讽刺向口径：画面若是耍帅/端正大片、没有夸张滑稽的讽刺表达 → intent 最多 2 分，"
            "reasons 写「没有讽刺到位：画面太帅太正经」；画出了丑态/颜艺/反噬喜感 → 正常打分。"
        )
    elif tone == "cute":
        lines.append(
            "可爱向口径：出现坏笑/阴笑/偷瞄/斜眼/舔舌/猥琐/色气表情 → intent 最多 2 分，"
            "reasons 写「表情跑偏：有猥琐感」；清爽元气、纯真笑 → 正常打分。"
        )
    lines += [
        "硬失败规则：hard_fails 里只能填「硬要求」中列出的项；硬要求为「无」时 hard_fails 必须是空数组 []。",
        "渲染口径：标准渲染——主体身份/辨识度与姿态应保住；画风要完整重译（笔触/材质/色彩/光影）；"
        "背景、氛围与配饰可以按创意画面重新经营，不得因为背景、氛围或配饰变了就判硬失败。",
        "画面质量问题（风格不足、细节差、创意没落地等）请写进 scores 和 reasons，不要填进 hard_fails。",
        "",
        "评分维度（1/3/5 锚点）：",
        *RUBRIC_LINES,
        "",
        "硬失败可选值：no_face_change / no_text / keep_composition / "
        "no_extra_limbs / element_complete",
        "只输出如下 JSON：",
        '{"scores": {"subject": 4, "style": 4, "clean": 4, "composition": 4, "intent": 4}, '
        '"hard_fails": ["no_text"], "reasons": ["一句话理由"], "suggestions": ["下一轮怎么改"]}',
    ]
    user_prompt = "\n".join(lines)
    extra = [
        {
            "type": "image_url",
            "image_url": {"url": _image_data_url(image_path)},
        }
    ]
    return SYSTEM_PROMPT, user_prompt, extra


def review_with_vlm(run, image_path: str | Path, brief: Brief) -> CriticVerdict:
    """走 gateway.chat 的 review.image 做画面评审。"""
    system_prompt, user_prompt, extra = build_review_messages(brief, image_path)
    text = gateway.chat(
        run,
        system_prompt,
        user_prompt,
        extra_user_content=extra,
        task="review.image",
    )
    if not text or str(text).lstrip().startswith("【MOCK】"):
        raise CriticError("评审模型不可用")
    return parse_verdict(str(text))


# ----------------------------------------------------------------------
# 统一入口
# ----------------------------------------------------------------------


def evaluate(
    run,
    image_path: str | Path,
    brief: Brief,
    *,
    reviewer=None,
    local_only: bool = False,
) -> CriticVerdict:
    """先本地体检，再按注入 / mock / VLM 顺序决定评审方式。"""
    local = local_check(image_path)
    if not local["ok"]:
        return CriticVerdict(
            passed=False,
            score=None,
            hard_fails=list(local["hard_fails"]),
            reasons=list(local["notes"]),
            method="local",
        )

    if local_only:
        return CriticVerdict(
            passed=True,
            score=None,
            reasons=["只做了本地体检，未做画面评审"],
            details={"local": local},
            method="local",
        )

    # 注入的 reviewer 必须排在 mock 判断之前，否则 mock 下无法模拟「不通过」
    if reviewer is not None:
        verdict = reviewer(image_path, brief)
        if not isinstance(verdict, CriticVerdict):
            raise CriticError("注入的 reviewer 必须返回 CriticVerdict")
        # 注入结果不是本地体检产出的，method 为空或残留默认 local 时标记为 injected
        if not verdict.method or verdict.method == "local":
            verdict.method = "injected"
        return verdict

    if getattr(run, "mock", False):
        return CriticVerdict(
            passed=True,
            score=None,
            reasons=["mock 模式：本地体检通过，未做画面评审"],
            details={"local": local},
            method="mock",
        )

    return review_with_vlm(run, image_path, brief)


# ----------------------------------------------------------------------
# 重试与展示辅助
# ----------------------------------------------------------------------


def should_retry(verdict: CriticVerdict, *, images_left: int) -> bool:
    """失败、还有额度、且不是内容被拒时，才建议重试。"""
    return (
        not verdict.passed
        and int(images_left) > 0
        and "content_refused" not in verdict.hard_fails
    )


def retry_note(verdict: CriticVerdict) -> str:
    """把建议（没有就理由）拼成一句给下一轮的话。"""
    source = verdict.suggestions or verdict.reasons
    seen: list[str] = []
    for item in source:
        text = str(item).strip()
        if text and text not in seen:
            seen.append(text)
    if not seen:
        return "按硬要求再试一次"
    return "；".join(seen)[:200]


def hard_fail_labels(verdict: CriticVerdict) -> list[str]:
    """硬失败转中文；未知值原样返回。"""
    return [HARD_LABELS.get(item, item) for item in verdict.hard_fails]
