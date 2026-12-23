"""图片与样式资源内联：MHTML 资源表优先，远端补抓，必要时压缩为 WebP。"""

from __future__ import annotations

import base64
import io
import mimetypes
import re
from urllib.parse import urljoin, urlsplit

import requests
from lxml import html as lhtml
from PIL import Image

from .fetcher import http_get


def _load_image_bytes(
    url: str,
    resources: dict[str, bytes],
    fetch_remote: bool,
    timeout: int = 12,
) -> bytes | None:
    if not url or url.startswith("data:"):
        return None
    if url in resources:
        return resources[url]
    if not fetch_remote or not url.startswith(("http://", "https://")):
        return None
    try:
        resp = http_get(url, timeout=timeout, retries=2)
        if len(resp.content) > 8 * 1024 * 1024:
            return None
        return resp.content
    except (requests.RequestException, RuntimeError):
        return None


def _compress_image(
    blob: bytes,
    max_kb: int = 300,
    max_side: int = 1600,
    quality: int = 80,
) -> tuple[bytes, str]:
    """超过阈值时缩放并转 WebP；失败则原样返回。"""
    if len(blob) <= max_kb * 1024:
        mime = mimetypes.guess_type("x.png")[0] if blob.startswith(b"\x89PNG") else ""
        return blob, mime or "image/png"
    try:
        with Image.open(io.BytesIO(blob)) as im:
            im.load()
            if max(im.size) > max_side:
                im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
            im.save(buf, format="WEBP", quality=quality, method=4)
            out = buf.getvalue()
            if len(out) < len(blob):
                return out, "image/webp"
    except Exception:
        pass
    return blob, "application/octet-stream"


def _guess_mime(url: str, blob: bytes) -> str:
    if blob.startswith(b"\x89PNG"):
        return "image/png"
    if blob.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if blob.startswith(b"GIF8"):
        return "image/gif"
    if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
        return "image/webp"
    if blob.lstrip().startswith(b"<svg"):
        return "image/svg+xml"
    mime = mimetypes.guess_type(urlsplit(url).path)[0]
    return mime or "image/png"


def inline_resources(
    body_html: str,
    base_url: str = "",
    resources: dict[str, bytes] | None = None,
    fetch_remote: bool = True,
    compress: bool = True,
    max_image_kb: int = 300,
) -> tuple[str, int, int]:
    """将正文中的图片替换为 data URL，返回 (新 HTML, 成功数, 失败数)。"""
    resources = resources or {}
    doc = lhtml.fromstring(f"<div>{body_html}</div>")
    ok = failed = 0

    for img in doc.xpath(".//img"):
        src = (img.get("src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        url = urljoin(base_url, src) if base_url else src
        blob = _load_image_bytes(url, resources, fetch_remote)
        blob = _load_image_bytes(src, resources, False) or blob
        if not blob:
            failed += 1
            continue
        if compress:
            blob, _ = _compress_image(blob, max_kb=max_image_kb)
        mime = _guess_mime(url, blob)
        img.set("src", f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}")
        ok += 1

    # 处理内联 style 中的 background-image
    url_pattern = re.compile(r"url\((['\"]?)([^)'\"]+)\1\)")
    for el in doc.xpath(".//*[@style]"):
        style = el.get("style", "")
        if "url(" not in style:
            continue

        def repl(m: re.Match) -> str:
            nonlocal ok, failed
            raw = m.group(2).strip()
            if raw.startswith("data:"):
                return m.group(0)
            url = urljoin(base_url, raw) if base_url else raw
            blob = _load_image_bytes(url, resources, fetch_remote)
            if not blob:
                failed += 1
                return m.group(0)
            if compress:
                blob, _ = _compress_image(blob, max_kb=max_image_kb)
            mime = _guess_mime(url, blob)
            ok += 1
            return f"url(data:{mime};base64,{base64.b64encode(blob).decode('ascii')})"

        el.set("style", url_pattern.sub(repl, style))

    out = "".join(lhtml.tostring(c, encoding="unicode") for c in doc)
    return out, ok, failed
