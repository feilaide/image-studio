"""看图画像（Scout）：出创意之前先让视觉模型看一眼图，给主体一张「要素卡」。

边界：
- 只读图 + 一次视觉调用；mock / 任何失败一律返回 {}，绝不阻断出图；
- 不落盘、不改图、不调生图；
- 只产出 {subject, traits, vibe, meme_potential, aesthetic_potential, why} 六个字段。
"""

from __future__ import annotations

from pathlib import Path

from agent.critic import _image_data_url
from modules import ark_chat, ark_client
from modules.retry import RetryExhausted, post_with_retry

MAX_SUBJECT = 60
MAX_TRAITS = 4
MAX_TRAIT_CHARS = 12
MAX_VIBE = 12
MAX_WHY = 60

POTENTIALS = ("high", "mid", "low")

SUBJECT_SYSTEM = """你是 Image Studio 的选题编辑。先看用户上传的这张图，再给图里的主体做一张要素卡。
只输出 JSON，不要解释、不要代码块，全部中文。字段：
{"subject":"主体是什么 + 姿态/构图的一句话（≤60 字，要具体，如「一只柯基，坐姿正面」「一位女生的户外侧脸」）",
 "traits":["只写从图里真能看到的自身特征，最多 4 个，每个 ≤12 字（外形/动作/表情/穿搭/体态），不编"],
 "vibe":"气质（≤12 字）：日常正经 / 搞笑有戏 / 氛围感 / 文艺 / 产品感",
 "meme_potential":"high | mid | low",
 "aesthetic_potential":"high | mid | low",
 "why":"一句话依据（≤60 字）"}

meme_potential 只评主体自身有没有梗潜质，不评「如果加道具会不会好玩」：
- high：主体自身有戏（夸张表情、搞怪动作，或自带大众共识符号：短腿柯基、橘猫、哈士奇、柴犬、二哈脸…）；
- low：普通宠物证件照、普通自拍、普通风景、静物——硬造梗只能靠堆道具；
- 拿不准就写 mid。不要讨好、不要一律写 high。
aesthetic_potential 评这张图做成「正常、体面、好看」的作品上限。"""


def _clean(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _potential(value) -> str:
    text = str(value or "").strip().lower()
    return text if text in POTENTIALS else "mid"


def normalize_subject(data) -> dict:
    """洗成六字段的要素卡；全空返回 {}（上游把 {} 当「没读到图」）。"""
    if not isinstance(data, dict):
        return {}

    subject = _clean(data.get("subject"), MAX_SUBJECT)
    traits: list[str] = []
    raw_traits = data.get("traits")
    if isinstance(raw_traits, (list, tuple)):
        for item in raw_traits:
            text = _clean(item, MAX_TRAIT_CHARS)
            if text and text not in traits:
                traits.append(text)
            if len(traits) >= MAX_TRAITS:
                break
    vibe = _clean(data.get("vibe"), MAX_VIBE)
    meme = _potential(data.get("meme_potential"))
    aesthetic = _potential(data.get("aesthetic_potential"))
    why = _clean(data.get("why"), MAX_WHY)

    if not subject and not traits and not vibe and not why:
        return {}
    return {
        "subject": subject,
        "traits": traits,
        "vibe": vibe,
        "meme_potential": meme,
        "aesthetic_potential": aesthetic,
        "why": why,
    }


def _call_vision(system: str, user: str, data_url: str) -> str:
    """默认视觉调用：方舟视觉接入点，写法与 modules/ark_client.analyze_image 一致。"""
    key = ark_client.ARK_API_KEY
    endpoint = ark_client.ARK_EP_VISION
    if not key or not endpoint:
        return ""
    payload = {
        "model": endpoint,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": user},
                ],
            },
        ],
        "thinking": {"type": "disabled"},
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        resp = post_with_retry(
            f"{ark_client.ARK_BASE_URL}/chat/completions",
            json=payload,
            headers=headers,
            timeout=ark_client.TIMEOUT,
        )
    except RetryExhausted:
        return ""
    if resp.status_code != 200:
        return ""
    try:
        content = resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return ""
    if isinstance(content, list):
        content = "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    return str(content or "").strip()


def read_subject(image_path, *, mock: bool = False, vision_fn=None) -> dict:
    """读一张图，返回要素卡；mock / 缺图 / 任何异常都返回 {}。"""
    if mock:
        return {}
    path = Path(image_path)
    if not path.is_file():
        return {}
    try:
        data_url = _image_data_url(path)
    except Exception:
        return {}

    caller = vision_fn or _call_vision
    user = "请给这张图里的主体做一张要素卡。"
    try:
        raw = caller(SUBJECT_SYSTEM, user, data_url)
    except Exception:
        return {}
    if not raw or str(raw).lstrip().startswith("【MOCK】"):
        return {}

    if isinstance(raw, dict):
        data = raw
    else:
        data = ark_chat.extract_json(str(raw))
    if not isinstance(data, dict):
        return {}
    return normalize_subject(data)
