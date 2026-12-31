"""123 号：中文网页搜索（Bing 中文 HTML 解析），失败一律静默返回 []。

边界：
- 只用标准库 + requests（项目已有依赖），不引新包；
- 不发任何写请求、不落盘；
- 任何异常 / 非 200 / 解析不到结果都返回 []，不抛。
"""

from __future__ import annotations

import base64
import html
import re
from urllib.parse import parse_qs, urlparse

import requests

BING_URL = "https://cn.bing.com/search"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_ITEM_RE = re.compile(r'<li class="b_algo".*?</li>', re.S)
_TITLE_RE = re.compile(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_SNIP_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.S)
_DATE_RE = re.compile(r'<(?:span|time)[^>]*class="[^"]*(?:news_dt|b_attr)[^"]*"[^>]*>(.*?)</(?:span|time)>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_MAX_TEXT = 120


def _clean(text) -> str:
    """去标签、反转义、压空白，截 120 字。"""
    value = _TAG_RE.sub(" ", str(text or ""))
    value = html.unescape(value)
    value = " ".join(value.split())
    return value[:_MAX_TEXT].strip()


def _unwrap(url: str) -> str:
    """Bing 跳转链接（/ck/a?...&u=a1<base64>）解出真实 URL；解不出就保留原串。"""
    value = str(url or "").strip()
    if "bing.com/ck/a" not in value:
        return value
    try:
        query = parse_qs(urlparse(value).query)
        raw = (query.get("u") or [""])[0]
        if not raw:
            return value
        payload = raw[2:] if raw.startswith("a1") else raw
        padded = payload + "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", "ignore")
        return decoded or value
    except Exception:
        return value


def parse_results(page: str, *, max_results: int = 6) -> list[dict]:
    """从 Bing 结果 HTML 里抽 [{"title","snippet","url","date"}]，同 url 去重。"""
    limit = max(1, int(max_results or 6))
    results: list[dict] = []
    seen: set[str] = set()
    for block in _ITEM_RE.findall(str(page or "")):
        title_match = _TITLE_RE.search(block)
        if not title_match:
            continue
        url = _unwrap(title_match.group(1))
        title = _clean(title_match.group(2))
        if not title or not url:
            continue
        snippet_match = _SNIP_RE.search(block)
        date_match = _DATE_RE.search(block)
        if url in seen:
            continue
        seen.add(url)
        results.append(
            {
                "title": title,
                "snippet": _clean(snippet_match.group(1)) if snippet_match else "",
                "url": url,
                "date": _clean(date_match.group(1)) if date_match else "",
            }
        )
        if len(results) >= limit:
            break
    return results


def search_web(query: str, *, max_results: int = 6, timeout: float = 8.0) -> list[dict]:
    """中文网页搜索 → [{"title","snippet","url","date"}]；任何异常/解析失败返回 []。"""
    text = str(query or "").strip()
    if not text:
        return []
    try:
        response = requests.get(
            BING_URL,
            params={"q": text, "setlang": "zh-CN", "count": int(max_results or 6)},
            headers=HEADERS,
            timeout=timeout,
        )
        if int(getattr(response, "status_code", 0) or 0) != 200:
            return []
        page = getattr(response, "text", "") or ""
    except Exception:
        return []
    return parse_results(page, max_results=max_results)
