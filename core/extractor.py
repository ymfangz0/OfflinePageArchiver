"""正文抽取、元数据补全与保真校验。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import urljoin

from lxml import html as lhtml
from readability import Document

try:
    import trafilatura
except ImportError:  # 允许在无 trafilatura 环境下降级运行
    trafilatura = None


@dataclass
class TocItem:
    level: int
    text: str
    anchor: str


@dataclass
class ExtractResult:
    title: str
    byline: str = ""
    date: str = ""
    site_name: str = ""
    body_html: str = ""
    toc: list[TocItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    char_count: int = 0
    image_count: int = 0


HIDE_DECL = re.compile(
    r"(?:^|;)\s*(?:visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?|display\s*:\s*none)\s*(?=;|$)",
    re.I,
)


def _normalize_visibility(root: lhtml.HtmlElement) -> int:
    """移除正文中带有实际内容的节点的延迟隐藏内联样式（微信公众号等站点）。"""
    fixed = 0
    for el in root.xpath(".//*[@style]"):
        style = el.get("style", "")
        if not HIDE_DECL.search(style):
            continue
        text_len = len(re.sub(r"\s+", "", "".join(el.itertext())))
        if text_len < 20 and not el.xpath(".//img"):
            continue
        cleaned = HIDE_DECL.sub("", style)
        cleaned = re.sub(r"^;+|;{2,}", ";", cleaned).strip("; \t\r\n")
        if cleaned:
            el.set("style", cleaned)
        else:
            del el.attrib["style"]
        fixed += 1
    return fixed


NOISE_XPATHS = [
    "//script",
    "//style",
    "//noscript",
    "//iframe",
    "//form",
    "//button",
    "//nav",
    "//footer",
    "//aside",
    "//header[not(.//h1) and not(.//h2)]",
    "//*[contains(@class,'google-ad') or contains(@class,'adsbygoogle')]",
    "//*[contains(@class,'breadcrumb') or contains(@class,'share-bar') or contains(@class,'recommend')]",
    "//*[contains(@id,'comments') or contains(@class,'comment-list')]",
]


def _meta_content(doc: lhtml.HtmlElement, *keys: str) -> str:
    for key in keys:
        for el in doc.xpath(f"//meta[@property='{key}' or @name='{key}']"):
            val = el.get("content", "").strip()
            if val:
                return unescape(val)
    return ""


def _metadata_from_trafilatura(html_text: str) -> dict:
    if trafilatura is None:
        return {}
    try:
        raw = trafilatura.extract(
            html_text,
            output_format="json",
            with_metadata=True,
            include_comments=False,
            include_tables=True,
            favor_precision=True,
        )
        if raw:
            import json

            return json.loads(raw)
    except Exception:
        pass
    return {}


def _normalize_images(root: lhtml.HtmlElement, base_url: str) -> None:
    for img in root.xpath(".//img"):
        raw = (
            img.get("data-src")
            or img.get("data-original")
            or img.get("data-lazy-src")
            or img.get("data-echo")
            or img.get("src")
            or ""
        ).strip()
        if raw and not raw.startswith(("data:", "blob:", "javascript:")):
            if base_url:
                raw = urljoin(base_url, raw)
            img.set("src", raw)
        for attr in list(img.attrib):
            if attr.startswith("data-") or attr in ("srcset", "sizes", "loading"):
                del img.attrib[attr]
    for source in root.xpath(".//picture/source"):
        parent = source.getparent()
        if parent is not None:
            parent.remove(source)


def _clean_noise(root: lhtml.HtmlElement, remove_xpaths: list[str]) -> None:
    for xp in NOISE_XPATHS + list(remove_xpaths):
        try:
            for node in root.xpath(xp):
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)
        except Exception:
            continue
    # 清除知乎站内搜索跳转等噪声链接，保留文字
    for a in root.xpath(".//a[@href]"):
        href = a.get("href", "")
        if "zhida.zhihu.com/search" in href:
            a.drop_tag()


def _clean_watermarks(root: lhtml.HtmlElement, patterns: list[str]) -> int:
    """移除站点注入正文的句子级水印（常伪装为 code/q/samp 等内联标签）。"""
    if not patterns:
        return 0
    rx = re.compile("|".join(patterns), re.I)
    removed = 0

    def hit(text: str) -> bool:
        if not text:
            return False
        norm = unicodedata.normalize("NFKC", text)
        compact = re.sub(r"[\s*＊_•·]+", "", norm)
        return bool(rx.search(norm) or rx.search(compact))

    for el in list(root.xpath(".//code | .//q | .//samp | .//span | .//font")):
        text = "".join(el.itertext())
        if hit(text) and len(text) < 120:
            parent = el.getparent()
            if parent is not None:
                tail = el.tail or ""
                prev = el.getprevious()
                parent.remove(el)
                if tail:
                    if prev is not None:
                        prev.tail = (prev.tail or "") + tail
                    else:
                        parent.text = (parent.text or "") + tail
                removed += 1
    for node in list(root.xpath(".//text()")):
        text = str(node)
        if not hit(text):
            continue
        norm = unicodedata.normalize("NFKC", text)
        cleaned = re.sub(r"https?://[a-z0-9.-]*99lib\.net|[a-z0-9.-]*99lib\.net", "", norm, flags=re.I)
        cleaned = re.sub(r"(?:九[\s*＊_•·]{0,3}){2}藏[\s*＊_•·]{0,3}书[\s*＊_•·]{0,3}网", "", cleaned)
        if cleaned != text:
            parent = node.getparent()
            if parent is None:
                continue
            if parent.text is not None and str(parent.text) == text:
                parent.text = cleaned
                removed += 1
            else:
                prev = node.getprevious()
                if prev is not None and prev.tail is not None and str(prev.tail) == text:
                    prev.tail = cleaned
                    removed += 1
    return removed


def _fingerprint(el: lhtml.HtmlElement) -> str:
    return re.sub(r"\s+", "", "".join(el.itertext())).strip()


def _restore_blocks(
    orig_html: str,
    fragment: lhtml.HtmlElement,
    warnings: list[str],
) -> None:
    """readability 对表格与代码块有误删风险，按原文指纹补回缺失块。"""
    try:
        orig = lhtml.fromstring(orig_html)
    except Exception:
        return
    for tag, label in (("table", "表格"), ("pre", "代码块")):
        orig_blocks = orig.xpath(f"//{tag}")
        if not orig_blocks:
            continue
        body_blocks = fragment.xpath(f".//{tag}")
        existing = {_fingerprint(b) for b in body_blocks if _fingerprint(b)}
        missing = [b for b in orig_blocks if _fingerprint(b) and _fingerprint(b) not in existing]
        if not missing:
            continue
        for block in missing:
            clone = lhtml.fromstring(lhtml.tostring(block, encoding="unicode"))
            target = None
            # 依据原文中该块之前最近的标题，尝试还原阅读顺序
            prev = block.getprevious()
            while prev is not None:
                heads = [prev] if prev.tag in ("h1", "h2", "h3", "h4") else prev.xpath(".//h1 | .//h2 | .//h3 | .//h4")
                if heads:
                    head_text = _fingerprint(heads[-1])
                    for cand in fragment.xpath(".//h1 | .//h2 | .//h3 | .//h4"):
                        if _fingerprint(cand) == head_text:
                            target = cand
                            break
                    if target is not None:
                        break
                prev = prev.getprevious()
            if target is not None:
                target.addnext(clone)
            else:
                fragment.append(clone)
        warnings.append(f"已从原文补回 {len(missing)} 个{label}")


def _build_toc(root: lhtml.HtmlElement) -> list[TocItem]:
    toc: list[TocItem] = []
    used: set[str] = set()
    for idx, el in enumerate(root.xpath(".//h1 | .//h2 | .//h3 | .//h4")):
        text = "".join(el.itertext()).strip()
        text = re.sub(r"\s+", " ", text)
        if not text:
            continue
        if len(text) > 80:
            text = text[:80] + "…"
        anchor = f"sec-{idx + 1}"
        while anchor in used:
            anchor += "-x"
        used.add(anchor)
        el.set("id", anchor)
        level = int(el.tag[1])
        toc.append(TocItem(level=level, text=text, anchor=anchor))
    return toc


def _check_fidelity(orig_html: str, body_html: str, warnings: list[str]) -> None:
    try:
        orig = lhtml.fromstring(orig_html)
        body = lhtml.fromstring(f"<div>{body_html}</div>")
    except Exception:
        return
    for tag in ("table", "pre"):
        before = sum(len("".join(x.itertext())) for x in orig.xpath(f"//{tag}"))
        after = sum(len("".join(x.itertext())) for x in body.xpath(f".//{tag}"))
        if before > 80 and after / before < 0.6:
            warnings.append(
                f"{tag} 内容仅保留 {after / before:.0%}，建议改用浏览器「另存为 MHTML」再粘贴路径"
            )


def extract_content(
    html_text: str,
    base_url: str = "",
    site_rule: dict | None = None,
) -> ExtractResult:
    """优先按站点 XPath 规则裁剪，否则由 readability-lxml 定位正文容器。"""
    warnings: list[str] = []
    meta = _metadata_from_trafilatura(html_text)
    orig_doc = lhtml.fromstring(html_text)

    title = (
        meta.get("title")
        or _meta_content(orig_doc, "og:title", "twitter:title")
        or (orig_doc.xpath("string(//title)").strip() if orig_doc.xpath("//title") else "")
        or "未命名网页"
    )
    title = re.sub(r"\s+", " ", title).strip()
    byline = (meta.get("author") or _meta_content(orig_doc, "author", "article:author") or "").strip()
    date = (meta.get("date") or _meta_content(orig_doc, "article:published_time", "date") or "").strip()
    site_name = (
        meta.get("sitename")
        or _meta_content(orig_doc, "og:site_name", "application-name")
        or ""
    ).strip()

    remove_xpaths = list((site_rule or {}).get("remove_xpaths", []))
    content_xpath = (site_rule or {}).get("content_xpath", "")
    title_xpath = (site_rule or {}).get("title_xpath", "")
    if title_xpath:
        try:
            custom = [
                "".join(el.itertext()).strip()
                for el in orig_doc.xpath(title_xpath)
                if "".join(el.itertext()).strip()
            ]
            if custom:
                title = re.sub(r"\s+", " ", custom[0]).strip()
        except Exception:
            pass

    fragment: lhtml.HtmlElement | None = None
    if content_xpath:
        try:
            nodes = orig_doc.xpath(content_xpath)
            if nodes:
                first = nodes[0]
                fragment = lhtml.fragment_fromstring(
                    lhtml.tostring(first, encoding="unicode"), create_parent="div"
                )
        except Exception as exc:
            warnings.append(f"站点正文规则未生效：{exc}")

    if fragment is None:
        try:
            summary = Document(html_text).summary()
            if summary:
                fragment = lhtml.fragment_fromstring(summary, create_parent="div")
        except Exception as exc:
            warnings.append(f"通用正文抽取失败，改用整页清洗：{exc}")

    if fragment is None:
        fragment = lhtml.fragment_fromstring(
            lhtml.tostring(orig_doc.find("body") or orig_doc, encoding="unicode"),
            create_parent="div",
        )
        warnings.append("未能识别正文区域，已保留整页内容，请检查输出")

    # 微信公众号「图片消息」正文 DOM 为空，图片顺序存放在 JS 元数据中
    if len(re.sub(r"\s+", "", "".join(fragment.itertext()))) < 40:
        try:
            from .carousel import build_carousel_fragment, extract_picture_pages

            pages = extract_picture_pages(html_text)
            if pages:
                desc = _meta_content(orig_doc, "description", "og:description")
                fragment = lhtml.fragment_fromstring(
                    build_carousel_fragment(pages, desc), create_parent="div"
                )
                warnings.append(f"检测到图片轮播消息，已按原顺序展开 {len(pages)} 张图片")
        except Exception as exc:
            warnings.append(f"轮播图片解析失败：{exc}")

    _clean_noise(fragment, remove_xpaths)
    wm_removed = _clean_watermarks(
        fragment, list((site_rule or {}).get("remove_watermark_patterns", []))
    )
    if wm_removed:
        warnings.append(f"已清除 {wm_removed} 处正文水印注入")
    _restore_blocks(html_text, fragment, warnings)
    hidden_fixed = _normalize_visibility(fragment)
    if hidden_fixed:
        warnings.append(f"已清除 {hidden_fixed} 处正文延迟隐藏样式（原站 JS 负责显示，离线文件需常显）")
    _normalize_images(fragment, base_url)
    toc = _build_toc(fragment)
    body_html = "".join(lhtml.tostring(c, encoding="unicode") for c in fragment)
    _check_fidelity(html_text, body_html, warnings)

    plain = re.sub(r"\s+", "", "".join(fragment.itertext()))
    return ExtractResult(
        title=title,
        byline=byline,
        date=date,
        site_name=site_name,
        body_html=body_html,
        toc=toc,
        warnings=warnings,
        char_count=len(plain),
        image_count=len(fragment.xpath(".//img")),
    )
