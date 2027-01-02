"""136 号：联网找图（Bing 图片结果解析 + 候选下载），失败一律静默返回 []/None。

边界：
- 只用标准库 + requests + PIL（项目已有依赖），不引新包；
- 只在用户显式触发时调用（手动「🌐 联网找图」面板 / 助手接到找图请求），不做后台轮询；
- 不写库记录（元素角色库 / 角色定妆图的入库由调用方决定），只把候选图落到调用方给的目录；
- 任何异常 / 非 200 / 解析不到 / 下载失败都返回 []/None，不抛；
- 服务端依赖 Bing 图片结果页的 HTML 结构（`<a class="iusc" m="{...}">`），改版或限流时会返回空。

用法：
    items = collect_images("永雏塔菲 表情包", work_dir=Path("outputs/_webimg/xxx"), limit=6)
    # -> [{"path": "...jpg", "title": "...", "purl": "来源页", "murl": "原图 URL"}]
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
from pathlib import Path

import requests
from PIL import Image

from modules.web_search import HEADERS

BING_IMG_URL = "https://cn.bing.com/images/search"

# 每个结果是一整个 <a class="iusc" ... m="{转义后的 JSON}">
_ITEM_RE = re.compile(r'<a[^>]+class="[^"]*iusc[^"]*"[^>]*>', re.S)
_M_RE = re.compile(r'\bm="([^"]+)"', re.S)
_TAG_RE = re.compile(r"<[^>]+>")

# 成人/低俗词：命中标题或原图 URL 直接跳过（不下载、不入候选）
_BLOCKED_WORDS = ("porn", "xxx", "hentai", "nude", "nsfw", "sex", "色情", "裸")

_MAX_TITLE = 60
_MAX_SIDE = 1600                    # 候选图长边上限（太大没必要，也省内存）
_MAX_BYTES = 8 * 1024 * 1024        # 单张上限 8MB


def _clean_title(text) -> str:
    """去标签、反转义、压空白，截 60 字。"""
    value = _TAG_RE.sub(" ", str(text or ""))
    value = html.unescape(value)
    value = " ".join(value.split())
    return value[:_MAX_TITLE].strip()


def _is_blocked(*texts) -> bool:
    """标题 / URL 里命中成人词就跳过。"""
    joined = " ".join(str(t or "") for t in texts).lower()
    return any(word in joined for word in _BLOCKED_WORDS)


def parse_image_results(page: str, *, max_results: int = 8) -> list[dict]:
    """从 Bing 图片结果页抽 [{"title","murl","turl","purl"}]，按 murl 去重。"""
    limit = max(1, int(max_results or 8))
    results: list[dict] = []
    seen: set[str] = set()
    for tag in _ITEM_RE.findall(str(page or "")):
        m_match = _M_RE.search(tag)
        if not m_match:
            continue
        try:
            raw = html.unescape(m_match.group(1))
            meta = json.loads(raw)
        except Exception:
            continue                      # 坏 JSON 跳过，不抛
        if not isinstance(meta, dict):
            continue
        murl = str(meta.get("murl") or "").strip()
        if not murl.startswith(("http://", "https://")):
            continue
        title = _clean_title(meta.get("t"))
        if murl in seen or _is_blocked(murl, title):
            continue
        seen.add(murl)
        results.append(
            {
                "title": title,
                "murl": murl,
                "turl": str(meta.get("turl") or "").strip(),
                "purl": str(meta.get("purl") or "").strip(),
            }
        )
        if len(results) >= limit:
            break
    return results


def search_images(
    query: str, *, max_results: int = 8, timeout: float = 8.0, get_fn=None
) -> list[dict]:
    """Bing 图片搜索 → [{"title","murl","turl","purl"}]；任何异常返回 []。"""
    text = str(query or "").strip()
    if not text:
        return []
    getter = get_fn or requests.get
    try:
        response = getter(
            BING_IMG_URL,
            params={"q": text, "form": "HDRSC2", "first": 1, "mkt": "zh-CN"},
            headers=HEADERS,
            timeout=timeout,
        )
        if int(getattr(response, "status_code", 0) or 0) != 200:
            return []
        page = getattr(response, "text", "") or ""
    except Exception:
        return []
    return parse_image_results(page, max_results=max_results)


def _read_bytes(response, *, max_bytes: int) -> bytes | None:
    """把响应体读成 bytes；超上限返回 None。兼容假响应（只有 .content）。"""
    chunks: list[bytes] = []
    total = 0
    iterator = getattr(response, "iter_content", None)
    if callable(iterator):
        try:
            for chunk in iterator(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    return None
                chunks.append(chunk)
        except Exception:
            return None
    else:
        content = getattr(response, "content", b"") or b""
        if len(content) > max_bytes:
            return None
        chunks.append(content)
    return b"".join(chunks)


def download_image(
    url: str,
    dest_dir,
    *,
    timeout: float = 10.0,
    max_bytes: int = _MAX_BYTES,
    get_fn=None,
) -> Path | None:
    """下载一张图 → 转存 JPEG（长边 ≤1600）到 dest_dir；失败返回 None。"""
    link = str(url or "").strip()
    if not link.startswith(("http://", "https://")):
        return None
    getter = get_fn or requests.get
    response = None
    try:
        response = getter(link, headers=HEADERS, timeout=timeout, stream=True)
        if int(getattr(response, "status_code", 0) or 0) != 200:
            return None
        data = _read_bytes(response, max_bytes=max_bytes)
    except Exception:
        return None
    finally:
        try:
            close = getattr(response, "close", None)
            if callable(close):
                close()
        except Exception:
            pass
    if not data:
        return None
    try:
        # 以图为准：content-type 不准也认（Lite 站点常把 jpg 标成 octet-stream）
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(data)) as opened:
            img = opened.convert("RGB")
    except Exception:
        return None
    try:
        if max(img.size) > _MAX_SIDE:
            ratio = _MAX_SIDE / float(max(img.size))
            size = (max(1, int(img.width * ratio)), max(1, int(img.height * ratio)))
            img = img.resize(size, Image.LANCZOS)
        folder = Path(dest_dir)
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{hashlib.sha1(link.encode('utf-8')).hexdigest()[:12]}.jpg"
        path = folder / name
        img.save(path, "JPEG", quality=90)
        return path
    except Exception:
        return None


def collect_images(
    query: str,
    *,
    work_dir,
    limit: int = 6,
    search_fn=None,
    download_fn=None,
) -> list[dict]:
    """搜 + 下：返回最多 limit 条 [{"path","title","purl","murl"}]；查不到返回 []。"""
    text = str(query or "").strip()
    if not text:
        return []
    want = max(1, int(limit or 6))
    search = search_fn or search_images
    download = download_fn or download_image
    folder = Path(work_dir)
    try:
        found = search(text, max_results=max(want * 2, 10))
    except Exception:
        return []
    items: list[dict] = []
    for item in list(found or []):
        if not isinstance(item, dict):
            continue
        murl = str(item.get("murl") or "").strip()
        if not murl:
            continue
        try:
            path = download(murl, folder)
        except Exception:
            path = None
        if not path:
            continue                      # 下载失败就跳到下一条补足张数
        items.append(
            {
                "path": str(path),
                "title": str(item.get("title") or ""),
                "purl": str(item.get("purl") or ""),
                "murl": murl,
            }
        )
        if len(items) >= want:
            break
    return items
