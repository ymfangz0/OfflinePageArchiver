"""模板渲染与离线 HTML 落盘：支持单页与单文件多章节合集。"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urldefrag

from lxml import html as lhtml

from .extractor import ExtractResult, TocItem
from .resources import inline_resources

if TYPE_CHECKING:
    from .crawler import CrawledChapter


def resource_path(name: str) -> Path:
    """兼容 PyInstaller 打包后的 _MEIPASS 与源码运行目录。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = Path(base) / name
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent.parent / name


def safe_filename(title: str, max_len: int = 80) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", title or "网页归档")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:max_len] or "网页归档"


def clean_title(title: str) -> str:
    """去掉站点后缀，如「网络协议 | 菜鸟教程」->「网络协议」。"""
    t = re.sub(r"\s*[|｜]\s*[^|｜]{1,20}$", "", title or "")
    t = re.sub(r"\s+-\s+[^-\s]{1,20}$", "", t)
    return t.strip() or title or "网页归档"


def _render_toc(result: ExtractResult) -> str:
    if not result.toc:
        return '<div class="nav-item" style="color:var(--ink-muted)">正文无标题层级</div>'
    lines = []
    for item in result.toc:
        cls = "nav-item" + (f" lv{item.level}" if item.level >= 3 else "")
        lines.append(
            f'<a class="{cls}" href="#{escape(item.anchor, quote=True)}">'
            f'{escape(item.text)}</a>'
        )
    return "\n".join(lines)


def _norm_toc(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _render_multi_toc(entries: list[tuple[int, str, str, list[TocItem]]]) -> str:
    lines = []
    for idx, ctitle, canchor, subs in entries:
        lines.append(
            f'<a class="nav-chapter" href="#{escape(canchor, quote=True)}">'
            f'{idx:02d} {escape(ctitle)}</a>'
        )
        # 正文中的 h1/h2 常与章节标题一致，先剔除重复项，再优先展示二级及以下小节
        unique = [s for s in subs if _norm_toc(s.text) != _norm_toc(ctitle)]
        shown = [s for s in unique if s.level >= 2] or unique
        for item in shown:
            cls = "nav-item" + (f" lv{item.level}" if item.level >= 3 else "")
            lines.append(
                f'<a class="{cls}" href="#{escape(item.anchor, quote=True)}">'
                f'{escape(item.text)}</a>'
            )
    return "\n".join(lines)


def _relink_body(body_html: str, base_url: str, url_map: dict[str, str]) -> str:
    """正文内指向已抓取章节的链接改写为内部锚点，其余转为绝对外链。"""
    if not body_html:
        return ""
    try:
        doc = lhtml.fromstring(f"<div>{body_html}</div>")
    except Exception:
        return body_html
    for a in doc.xpath(".//a[@href]"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        full = urldefrag(urljoin(base_url, href))[0]
        if full in url_map:
            a.set("href", url_map[full])
            a.set("class", (a.get("class", "") + " internal-link").strip())
        else:
            a.set("href", full)
            a.set("target", "_blank")
            a.set("rel", "noopener")
    return "".join(lhtml.tostring(c, encoding="unicode") for c in doc)


def _prefix_anchors(body_html: str, prefix: str) -> tuple[str, list[TocItem]]:
    """为章节内标题加唯一锚点前缀，避免跨章节 id 冲突。"""
    try:
        doc = lhtml.fromstring(f"<div>{body_html}</div>")
    except Exception:
        return body_html, []
    toc: list[TocItem] = []
    for idx, el in enumerate(doc.xpath(".//h1 | .//h2 | .//h3 | .//h4"), 1):
        text = re.sub(r"\s+", " ", "".join(el.itertext()).strip())
        if not text:
            continue
        if len(text) > 80:
            text = text[:80] + "…"
        anchor = f"{prefix}-sec-{idx}"
        el.set("id", anchor)
        toc.append(TocItem(level=int(el.tag[1]), text=text, anchor=anchor))
    return "".join(lhtml.tostring(c, encoding="unicode") for c in doc), toc


def _finish_template(mapping: dict[str, str]) -> str:
    tpl = resource_path("template.html").read_text(encoding="utf-8")
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: mapping.get(m.group(1), ""), tpl)


def _build_stats(items: list[tuple[int, str, int]]) -> str:
    return "".join(f'<div class="stat"><b>{v}</b><span>{label}</span></div>' for v, label in items)


def build_archive(
    result: ExtractResult,
    source_url: str = "",
    resources: dict[str, bytes] | None = None,
    base_url: str = "",
    inline_images: bool = True,
    compress_images: bool = True,
    max_image_kb: int = 300,
    fetch_remote: bool = True,
) -> tuple[str, dict]:
    """组装单文件离线 HTML，返回 (html_text, 统计信息)。"""
    body = result.body_html
    inlined = failed = 0
    if inline_images and result.image_count:
        body, inlined, failed = inline_resources(
            body,
            base_url=base_url,
            resources=resources,
            fetch_remote=fetch_remote,
            compress=compress_images,
            max_image_kb=max_image_kb,
        )

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    meta_parts = []
    if result.site_name:
        meta_parts.append(f"来源：{escape(result.site_name)}")
    if result.byline:
        meta_parts.append(f"作者：{escape(result.byline)}")
    if result.date:
        meta_parts.append(f"发布：{escape(result.date)}")
    if source_url and source_url.startswith(("http://", "https://")):
        meta_parts.append(f'原文：<a href="{escape(source_url, quote=True)}">{escape(source_url)}</a>')

    stats = _build_stats([
        (f"{result.char_count:,}", "正文字数"),
        (result.image_count, "图片"),
        (inlined, "已内联"),
        (len(result.toc), "标题"),
    ])

    html = _finish_template({
        "TITLE": escape(result.title),
        "SUBTITLE": escape(result.site_name or "离线阅读归档"),
        "META": " · ".join(meta_parts) or "由网页离线归档器生成",
        "STATS": stats,
        "TOC_TITLE": "本页目录 · 点击跳转",
        "TOC": _render_toc(result),
        "BODY": body,
        "GENERATED": now,
    })

    return html, {
        "chars": result.char_count,
        "images": result.image_count,
        "inlined": inlined,
        "failed_images": failed,
        "toc": len(result.toc),
        "chapters": 1,
        "generated": now,
    }


def build_multi_archive(
    chapters: list[CrawledChapter],
    title: str = "",
    source_url: str = "",
    inline_images: bool = True,
    compress_images: bool = True,
    max_image_kb: int = 300,
    fetch_remote: bool = True,
) -> tuple[str, dict]:
    """将多章正文合成为单文件多章节 HTML，目录与正文内链全部指向内部锚点。"""
    url_map = {urldefrag(c.url)[0]: f"lec-{i}" for i, c in enumerate(chapters, 1)}
    rendered_articles: list[str] = []
    toc_entries: list[tuple[int, str, str, list[TocItem]]] = []
    total_chars = total_images = inlined = failed = 0
    site_name = ""

    for idx, ch in enumerate(chapters, 1):
        res = ch.result
        if not site_name and res.site_name:
            site_name = res.site_name
        anchor = f"lec-{idx}"
        ctitle = clean_title(res.title)
        body = _relink_body(res.body_html, ch.base_url or ch.url, url_map)
        body, subs = _prefix_anchors(body, anchor)
        if not subs:
            body = f'<h2 id="{anchor}-sec-1">{escape(ctitle)}</h2>' + body
            subs = [TocItem(level=2, text=ctitle, anchor=f"{anchor}-sec-1")]

        if inline_images and res.image_count:
            body, n_in, n_fail = inline_resources(
                body,
                base_url=ch.base_url,
                resources=ch.resources,
                fetch_remote=fetch_remote,
                compress=compress_images,
                max_image_kb=max_image_kb,
            )
            inlined += n_in
            failed += n_fail

        rendered_articles.append(
            f'<article class="lecture" id="{anchor}" data-url="{escape(ch.url, quote=True)}">{body}</article>'
        )
        toc_entries.append((idx, ctitle, anchor, subs))
        total_chars += res.char_count
        total_images += res.image_count

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    doc_title = clean_title(title) or (toc_entries[0][1] if toc_entries else "离线合集")
    meta_parts = []
    if site_name:
        meta_parts.append(f"来源：{escape(site_name)}")
    meta_parts.append(f"共 {len(chapters)} 章")
    if source_url.startswith(("http://", "https://")):
        meta_parts.append(f'起始页：<a href="{escape(source_url, quote=True)}">{escape(source_url)}</a>')

    stats = _build_stats([
        (len(chapters), "章节"),
        (f"{total_chars:,}", "正文字数"),
        (total_images, "图片"),
        (inlined, "已内联"),
    ])

    html = _finish_template({
        "TITLE": escape(doc_title),
        "SUBTITLE": escape(f"{site_name or '离线教程合集'} · 多章节完整归档"),
        "META": " · ".join(meta_parts),
        "STATS": stats,
        "TOC_TITLE": "教程目录 · 点击跳转",
        "TOC": _render_multi_toc(toc_entries),
        "BODY": "\n".join(rendered_articles),
        "GENERATED": now,
    })

    return html, {
        "chars": total_chars,
        "images": total_images,
        "inlined": inlined,
        "failed_images": failed,
        "toc": sum(len(e[3]) for e in toc_entries),
        "chapters": len(chapters),
        "generated": now,
    }


def save_archive(html: str, output_dir: Path, title: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{safe_filename(title)}.html"
    stamp = 1
    while path.exists():
        path = output_dir / f"{safe_filename(title)}_{stamp}.html"
        stamp += 1
    path.write_text(html, encoding="utf-8")
    return path
