"""微信公众号「图片消息 / 轮播图」解析：从页面 JS 元数据按原顺序提取图片。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape, unescape


@dataclass
class CarouselPage:
    url: str
    width: int = 0
    height: int = 0


def _top_level_objects(text: str, key: str) -> list[str]:
    """用括号栈切出 `key: [ { ... }, { ... } ]` 中的顶层对象，兼容 JS 对象字面量。"""
    m = re.search(rf"\b{re.escape(key)}\s*:\s*\[", text)
    if not m:
        return []
    i = m.end()
    stack = ["["]
    objects: list[str] = []
    obj_start: int | None = None
    while i < len(text) and stack:
        c = text[i]
        if c in ("'", '"'):
            quote = c
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    break
                i += 1
        elif c in "{[":
            if c == "{" and len(stack) == 1:
                obj_start = i
            stack.append(c)
        elif c in "}]":
            stack.pop()
            if c == "}" and len(stack) == 1 and obj_start is not None:
                objects.append(text[obj_start : i + 1])
                obj_start = None
        i += 1
    return objects


def _js_string(raw: str) -> str:
    """解码 JS 字符串中的转义序列并还原 HTML 实体。"""
    return unescape(
        raw.replace(r"\x26", "&")
        .replace(r"\x22", '"')
        .replace(r"\x27", "'")
        .replace(r"\/", "/")
    ).strip()


def extract_picture_pages(html_text: str) -> list[CarouselPage]:
    """按 DOM 顺序提取微信轮播图片。非轮播文章返回空列表。"""
    objects = _top_level_objects(html_text, "picture_page_info_list")
    pages: list[CarouselPage] = []
    seen: set[str] = set()
    for obj in objects:
        m = re.search(r"\bcdn_url\s*:\s*'([^']+)'", obj)
        if not m:
            continue
        url = _js_string(m.group(1))
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        w = re.search(r"\bwidth\s*:\s*'?(\d+)'?", obj)
        h = re.search(r"\bheight\s*:\s*'?(\d+)'?", obj)
        pages.append(
            CarouselPage(
                url=url,
                width=int(w.group(1)) if w else 0,
                height=int(h.group(1)) if h else 0,
            )
        )
        seen.add(url)
    return pages


def build_carousel_fragment(pages: list[CarouselPage], description: str = "") -> str:
    """将轮播图按原顺序展开为纵向图文，每张图带小节标题以便目录跳转。"""
    parts: list[str] = []
    if description:
        parts.append(f"<p>{escape(description)}</p>")
    total = len(pages)
    for idx, page in enumerate(pages, 1):
        parts.append(f"<h2>第 {idx} 张 / 共 {total} 张</h2>")
        size = f" width=\"{page.width}\" height=\"{page.height}\"" if page.width and page.height else ""
        parts.append(f'<p><img src="{page.url}" alt="第 {idx} 张 / 共 {total} 张"{size}></p>')
    return "".join(parts)
