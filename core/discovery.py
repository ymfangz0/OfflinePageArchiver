"""目录发现与质量评分：静态 HTML 与 JS 渲染后的 DOM 共用同一套逻辑。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urldefrag

from lxml import html as lhtml

GENERIC_NAV_XPATHS = [
    "//aside//a[@href]",
    (
        "//*[contains(@class,'sidebar') or contains(@class,'side-bar') or "
        "contains(@class,'sidenav') or contains(@class,'side-nav') or "
        "contains(@class,'toc') or contains(@class,'catalog') or "
        "contains(@class,'outline') or contains(@class,'chapter-list') or "
        "contains(@id,'sidebar') or contains(@id,'toc') or contains(@id,'catalog')]"
        "//a[@href]"
    ),
    # 小说 / 文档站常见的 <dl id="dir"> 目录定义列表
    (
        "//dl[contains(@id,'dir') or contains(@class,'dir') or "
        "contains(@id,'chapter') or contains(@class,'chapter') or "
        "contains(@id,'catalog') or contains(@class,'catalog')]//a[@href]"
    ),
]

SKIP_EXT = re.compile(
    r"\.(pdf|zip|rar|7z|exe|dmg|png|jpe?g|gif|svg|webp|css|js|mp4|mp3|"
    r"doc|docx|xls|xlsx|ppt|pptx)(\?|$)",
    re.I,
)
BAD_HREF = re.compile(r"^(javascript:|mailto:|tel:|data:|#)", re.I)
CONTAINER_HINT = re.compile(
    r"sidebar|side-bar|sidenav|side-nav|toc|catalog|outline|chapter-list|"
    r"(?:^|[\s_-])dir(?:$|[\s_-])|目录", re.I
)


@dataclass
class Chapter:
    url: str
    title: str
    order: int = 0


@dataclass
class DiscoveryResult:
    chapters: list[Chapter] = field(default_factory=list)
    score: float = 0.0
    found: bool = False
    reason: str = ""
    prefix: str = ""
    used_source: str = ""


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _dir_of(url: str) -> str:
    path = urlsplit(url).path or "/"
    if path.endswith("/"):
        return path
    return path.rsplit("/", 1)[0] + "/"


def _has_nav_container(el: lhtml.HtmlElement) -> bool:
    cur = el
    for _ in range(6):
        if cur is None:
            break
        sig = " ".join(filter(None, [cur.get("id", ""), cur.get("class", "")]))
        if CONTAINER_HINT.search(sig):
            return True
        cur = cur.getparent()
    return False


def _collect_links(
    doc: lhtml.HtmlElement,
    base_url: str,
    xpaths: list[str],
    scheme: str,
    host: str,
    prefix: str,
) -> list[tuple[str, str, bool]]:
    """返回 (规范化URL, 锚文本, 是否来自目录容器) 列表，保持 DOM 顺序。"""
    seen: set[str] = set()
    out: list[tuple[str, str, bool]] = []
    for xp in xpaths:
        try:
            nodes = doc.xpath(xp)
        except Exception:
            continue
        for a in nodes:
            href = (a.get("href") or "").strip()
            if not href or BAD_HREF.match(href) or SKIP_EXT.search(href):
                continue
            full = urldefrag(urljoin(base_url, href))[0]
            parts = urlsplit(full)
            if parts.scheme != scheme or (scheme in ("http", "https") and parts.netloc != host):
                continue
            if prefix and prefix != "/" and not parts.path.startswith(prefix):
                continue
            title = _clean("".join(a.itertext()))
            if not title or len(title) > 60:
                continue
            if full in seen:
                continue
            seen.add(full)
            out.append((full, title, _has_nav_container(a)))
    return out


def _score(
    chapters: list[Chapter],
    prefix: str,
    nav_hits: int,
    container_hits: int,
    start_url: str,
    explicit_rule: bool,
) -> tuple[float, str]:
    n = len(chapters)
    if n == 0:
        return 0.0, "未发现任何候选章节链接"

    prefix_ratio = (
        sum(1 for c in chapters if urlsplit(c.url).path.startswith(prefix)) / n
        if prefix and prefix != "/"
        else 0.0
    )
    text_ratio = sum(1 for c in chapters if 2 <= len(c.title) <= 40) / n
    container_ratio = container_hits / n
    start_hit = 1.0 if start_url in {c.url for c in chapters} else 0.0

    # 大量链接高度集中于同一目录前缀且锚文本规范，是章节目录的强特征
    coherent_bonus = 15.0 if n >= 10 and prefix_ratio >= 0.9 and text_ratio >= 0.6 else 0.0
    score = (
        min(n / 10, 1.0) * 15
        + prefix_ratio * 20
        + container_ratio * 25
        + text_ratio * 10
        + (25.0 if nav_hits > 0 else 0.0)
        + start_hit * 5
        + coherent_bonus
    )
    threshold = 45.0 if explicit_rule else 55.0
    min_count = 2 if explicit_rule else 3
    if score >= threshold and n >= min_count:
        return round(score, 1), f"目录评分 {score:.0f}（{n} 章，前缀 {prefix}）"
    return round(score, 1), f"目录评分 {score:.0f} 未达阈值（{n} 章，前缀 {prefix}）"


def discover_chapters(
    html_text: str,
    base_url: str,
    site_rule: dict | None = None,
) -> DiscoveryResult:
    """从任意 HTML（原始响应或浏览器渲染结果）中发现有序教程目录。"""
    if not html_text or not base_url:
        return DiscoveryResult(reason="缺少 HTML 或基础 URL")

    try:
        doc = lhtml.fromstring(html_text)
    except Exception as exc:
        return DiscoveryResult(reason=f"HTML 解析失败：{exc}")

    start_url = urldefrag(base_url)[0]
    sp = urlsplit(start_url)
    host, scheme = sp.netloc, sp.scheme
    if scheme not in ("http", "https", "file"):
        return DiscoveryResult(reason=f"不支持的 URL 协议：{scheme}")
    rule = site_rule or {}
    explicit_rule = bool(rule.get("nav_xpaths"))
    prefix = rule.get("url_prefix") or _dir_of(start_url)
    if prefix.startswith(("http://", "https://", "file://")):
        prefix = urlsplit(prefix).path or "/"
    nav_xpaths = list(rule.get("nav_xpaths") or []) + GENERIC_NAV_XPATHS

    links = _collect_links(doc, base_url, nav_xpaths, scheme, host, prefix)
    used_source = "规则+通用目录容器"

    # 兜底：若目录容器未命中足够链接，放宽到全页链接并按公共目录前缀分组选最大组
    if len(links) < 3:
        allowed_prefix = prefix if rule.get("url_prefix") else ""
        candidates = _collect_links(doc, base_url, nav_xpaths, scheme, host, "")
        if len(candidates) < 3:
            candidates = _collect_links(doc, base_url, ["//a[@href]"], scheme, host, allowed_prefix)
        groups: dict[str, list[tuple[str, str, bool]]] = {}
        for url, title, hint in candidates:
            key = _dir_of(url)
            groups.setdefault(key, []).append((url, title, hint))
        if groups:
            best_key, best = max(groups.items(), key=lambda kv: len(kv[1]))
            if len(best) >= max(3, len(links)):
                links = best
                prefix = best_key
                used_source = "全页公共前缀兜底"

    chapters = [Chapter(url=u, title=t, order=i) for i, (u, t, _) in enumerate(links, 1)]
    nav_hits = len(rule.get("nav_xpaths") or [])
    container_hits = sum(1 for _, _, hint in links if hint)
    score, reason = _score(chapters, prefix, nav_hits, container_hits, start_url, explicit_rule)
    found = score >= (45.0 if explicit_rule else 55.0) and len(chapters) >= (2 if explicit_rule else 3)

    return DiscoveryResult(
        chapters=chapters if found else [],
        score=score,
        found=found,
        reason=reason,
        prefix=prefix,
        used_source=used_source,
    )
