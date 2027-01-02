"""138 号：助手侧「联网找图」纯逻辑 —— 解析找图请求 / 点名入库 / 候选话术。

边界：
- 只有 `collect_for` 会联网（且只在真实模式被调用），失败一律返回 []，不抛；
- 默认不入库：`save_picked` 只在用户点名「第 N 张」后由调用方触发；
- 不调生图 / 对话大模型 API，不写作品库；
- 候选图落 `outputs/_webimg/<时间戳>_<slug>/`（与手动「🌐 联网找图」面板同目录约定）。
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from PIL import Image

from modules import elements, meme

BASE_DIR = Path(__file__).parent.parent
WEBIMG_DIR = BASE_DIR / "outputs" / "_webimg"

# 注入点：单测把它换成假函数，就不真联网
COLLECT_FN = None

# 找图动作词 / 落库意图词（命中即认为是「帮我找图入库」）
_ACTION_WORDS = ("找", "搜", "收集", "搜集", "下载", "来几张", "找几张", "来点", "找一些")
_STORE_WORDS = (
    "元素角色库", "角色库", "元素库", "入库", "放进去", "存进", "放到", "放进",
    "存为角色", "存成角色", "存为元素", "存成元素", "存为", "存成",
)

# 请求里要剥掉的指令腔（长的放前面）
_NOISE_WORDS = (
    "帮我", "帮忙", "麻烦", "能不能", "可不可以", "请你", "请",
    "收集一下", "搜集一下", "收集", "搜集", "找一些", "找几张", "来几张",
    "网络热门", "网络", "热门", "梗图", "形象图", "图片", "照片",
    "一下", "一些", "几张", "一点", "来点", "找图", "搜图", "找", "搜", "下载",
    "放到", "放进", "存进", "存到", "入库", "放进去",
    "存为角色", "存成角色", "存为元素", "存成元素", "名字叫", "名字是", "存为", "存成",
    "元素角色库", "元素库", "角色库", "里面", "里",
    "的", "，", ",", "。", "请", "图",
)

_PICK_NAME_RE = re.compile(r"名字[叫是为：:\s]*\s*([^\s，。！？,.!?、；;]+)")
_PICK_SAVE_RE = re.compile(r"(?:存为|存成|存做)\s*([^\s，。！？,.!?、；;]+)")
_PICK_CALL_RE = re.compile(r"叫\s*([^\s，。！？,.!?、；;]+)")
_RESERVED_NAMES = {"元素", "角色", "元素库", "角色库", "主角", "角色里", "元素里"}

_REQUEST_NAME_RE = re.compile(r"(?:存为|存成|名字叫|名字是|叫)\s*([^\s，。！？,.!?、；;]+)")


def _slug(text: str, limit: int = 12) -> str:
    """只留中文 / 字母 / 数字，取前 12 个字（候选图目录名）。"""
    clean = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(text or ""))
    return clean[:limit] or "webimg"


def _strip_noise(text: str) -> str:
    """剥掉指令腔，剩下的当搜索关键词。"""
    value = str(text or "")
    for word in _NOISE_WORDS:
        value = value.replace(word, " ")
    return " ".join(value.split()).strip(" 　,，。.！!？?、；;")


def parse_collect_request(text: str) -> dict | None:
    """「帮我找几张 XX 的图放到元素角色库」→ {query, name, kind}；不是这类话返回 None。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    has_action = any(word in raw for word in _ACTION_WORDS)
    has_store = any(word in raw for word in _STORE_WORDS)
    simple = ("找图" in raw or "搜图" in raw) and ("角色" in raw or "元素" in raw)
    if not ((has_action and has_store) or simple):
        return None
    # 只说了「找几张图」但没提落库的，交给普通对话分支
    if not has_store:
        return None
    # 名字：跳过「存为角色 / 存为元素」这种把类型当名字的匹配，再往后找「名字叫 X」
    name = ""
    query_src = raw
    for name_match in _REQUEST_NAME_RE.finditer(raw):
        cand = name_match.group(1)
        if cand in _RESERVED_NAMES:
            continue
        name = cand[:12]
        query_src = (raw[: name_match.start()] + " " + raw[name_match.end():]).strip()
        break
    query = _strip_noise(query_src)[:40] or raw[:40]
    if not name:
        name = query.replace(" ", "")[:12]
    if any(word in raw for word in ("存为角色", "存成角色", "主角")):
        kind = "角色"
    elif any(word in raw for word in ("存为元素", "存成元素", "元素")):
        kind = "元素"
    else:
        kind = "角色"
    return {"query": query, "name": name, "kind": kind}


def _parse_indices(text: str, total: int) -> list[int] | str:
    """解析「第 2 张 / 1、3 / 都要」→ 0 基下标列表；解析不到返回空列表。"""
    raw = str(text or "")
    nums: list[int] = []
    for match in re.finditer(r"第\s*(\d+)\s*[张个]?", raw):
        nums.append(int(match.group(1)))
    if not nums:
        nums = [int(item) for item in re.findall(r"\d+", raw)]
    if not nums:
        # 没报具体张数，才把「都要 / 全部」当全选
        if any(word in raw for word in ("都要", "全部", "都存", "都留", "都入库")):
            return [] if total <= 0 else list(range(total))
        return []
    picked: list[int] = []
    for num in nums:
        if 1 <= num <= total:
            if num - 1 not in picked:
                picked.append(num - 1)
    return picked


def parse_collect_pick(text: str, total: int) -> dict | None:
    """挂着候选时的点名：「第 2 张，存为 XX」→ {indices, name, kind}；不是点名返回 None。"""
    raw = str(text or "").strip()
    if not raw or total <= 0:
        return None
    indices = _parse_indices(raw, total)
    if isinstance(indices, str) or not indices:
        # 有数字但全越界 → 明确回一句；完全没数字 → 不是点名
        if re.search(r"\d", raw):
            return {"indices": [], "name": "", "kind": None,
                    "error": f"只有 {total} 张候选，选 1–{total}"}
        return None
    name = ""
    for pattern in (_PICK_NAME_RE, _PICK_SAVE_RE, _PICK_CALL_RE):
        match = pattern.search(raw)
        if match and match.group(1) not in _RESERVED_NAMES:
            name = match.group(1)[:16]
            break
    if any(word in raw for word in ("存为元素", "存成元素", "元素库", "元素角色库")):
        kind = "元素"
    elif any(word in raw for word in ("存为角色", "存成角色", "角色库", "主角")):
        kind = "角色"
    else:
        kind = None
    return {"indices": indices, "name": name, "kind": kind}


def candidates_text(query: str, items: list[dict]) -> str:
    """候选话术：一行一张 + 尾行教怎么点名入库。"""
    rows = list(items or [])
    head = f"我找到 {len(rows)} 张候选（图来自网络，可能有水印/版权图，挑着用）："
    lines = [head]
    for index, item in enumerate(rows):
        title = str(item.get("title") or "未命名")[:24]
        source = str(item.get("purl") or "网络")
        lines.append(f"第 {index + 1} 张：{title}（来源：{source}）")
    lines.append(
        "回复『第 2 张，存为 永雏塔菲』我就存进元素角色库"
        "（默认存为角色，说『存为元素』就进元素库）"
    )
    return "\n".join(lines)


def _load_image(path) -> Image.Image | None:
    try:
        return Image.open(path).convert("RGB")
    except Exception:
        return None


def save_picked(
    items: list[dict], indices, name: str, kind: str, *, query: str = ""
) -> tuple[list[str], list[str]]:
    """把点名的候选图存成角色 / 元素。返回 (已保存名字列表, 失败说明列表)，不抛。"""
    rows = list(items or [])
    order = [i for i in (indices or []) if isinstance(i, int) and 0 <= i < len(rows)]
    saved: list[str] = []
    fails: list[str] = []
    if not order:
        return saved, ["没选到有效的那一张"]
    base = str(name or "").strip()
    if not base:
        return saved, ["缺名字：回一句『第 2 张，存为 名字』"]
    if str(kind or "") == "角色":
        if len(order) > 1:
            fails.append("角色定妆图只能一张，其余可选存为元素")
        item = rows[order[0]]
        img = _load_image(item.get("path"))
        if img is None:
            return saved, ["候选图打不开，重新搜一次"]
        try:
            meme.save_character(img, base)
        except Exception as exc:
            return saved, [f"存角色失败：{exc}"]
        saved.append(base)
        return saved, fails
    for seq, index in enumerate(order, 1):
        item = rows[index]
        target = base if len(order) == 1 else f"{base}_{seq}"
        img = _load_image(item.get("path"))
        if img is None:
            fails.append(f"{target}：候选图打不开，跳过")
            continue
        try:
            elements.save_element(
                name=target,
                description=f"联网找图：{query}"[:60],
                reference_img=img,
                source=str(item.get("purl") or item.get("murl") or ""),
            )
        except Exception as exc:
            fails.append(f"{target}：{exc}")
            continue
        saved.append(target)
    return saved, fails


def collect_for(query: str, *, limit: int = 6, work_dir=None) -> list[dict]:
    """真实联网找图（注入点 `COLLECT_FN`）；查不到 / 异常返回 []。"""
    text = str(query or "").strip()
    if not text:
        return []
    folder = Path(work_dir) if work_dir else WEBIMG_DIR / (
        f"{datetime.now():%Y%m%d_%H%M%S}_{_slug(text)}"
    )
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if COLLECT_FN is not None:
            return list(COLLECT_FN(text, work_dir=folder, limit=limit) or [])
        from modules import image_search

        return list(image_search.collect_images(text, work_dir=folder, limit=limit) or [])
    except Exception:
        return []
