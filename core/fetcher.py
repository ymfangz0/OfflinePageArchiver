"""输入归一化：支持 URL、本地 HTML、本地 MHTML 与直接粘贴的 HTML 片段。"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import url2pathname

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class ChallengeError(RuntimeError):
    """站点启用了 Cloudflare 等人机验证，自动请求被拦截。"""


CHALLENGE_HINT = (
    "该站点启用了 Cloudflare 人机验证（安全挑战），普通 HTTP 请求被拦截。\n"
    "推荐处理方式：勾选「浏览器辅助（人机验证）」，在弹出的浏览器中完成一次验证，"
    "程序将复用同一浏览器会话逐章抓取（URL 与 MHTML 来源均适用）。\n"
    "兜底方式：在浏览器打开该页，按 Ctrl+S 另存为「网页，单个文件（.mhtml）」，"
    "将本地文件路径粘贴到「来源」；若需抓取全部章节，再配合勾选浏览器辅助。"
)


def is_challenge_page(html_text: str) -> bool:
    """识别 Cloudflare 「请稍候 / Just a moment」人机验证页。"""
    if not html_text:
        return False
    head = html_text[:20000].lower()
    markers = ("challenges.cloudflare.com", "_cf_chl_opt", "cf-browser-verification", "cf_chl_rt_tk")
    if not any(m in head for m in markers):
        return False
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.S | re.I)
    title = (m.group(1) if m else "").strip().lower()
    return (
        "just a moment" in title
        or "请稍候" in title
        or "attention required" in title
        or "checking your browser" in head
    )


@dataclass
class SourceData:
    html: str
    base_url: str
    resources: dict[str, bytes] = field(default_factory=dict)
    source_type: str = "url"  # url | html | mhtml | text
    final_url: str = ""
    warnings: list[str] = field(default_factory=list)


def _decode_bytes(data: bytes, declared: str | None = None) -> str:
    """按声明编码 -> UTF-8 -> GB18030 的顺序解码，避免中文站乱码。"""
    candidates: list[str] = []
    if declared:
        candidates.append(declared)
    candidates.extend(["utf-8-sig", "utf-8", "gb18030"])
    for enc in candidates:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def parse_mhtml(data: bytes) -> tuple[str, dict[str, bytes], str]:
    """解析 MHTML（浏览器「另存为 -> 网页，单个文件」），返回主 HTML、资源表与基础 URL。"""
    msg = BytesParser(policy=policy.default).parsebytes(data)
    resources: dict[str, bytes] = {}
    main_html = ""
    main_location = ""
    for part in msg.walk():
        if part.is_multipart():
            continue
        blob = part.get_payload(decode=True) or b""
        loc = part.get("Content-Location")
        if loc:
            resources[loc.strip("<>")] = blob
        if not main_html and part.get_content_type() == "text/html":
            main_html = _decode_bytes(blob, part.get_content_charset())
            main_location = (loc or "").strip("<>")
    base_url = main_location or ""
    normalized: dict[str, bytes] = {}
    for key, blob in resources.items():
        normalized[key] = blob
        if base_url:
            normalized[urljoin(base_url, key)] = blob
    return main_html, normalized, base_url


def file_uri_to_path(uri: str) -> str:
    """将 file:// URI 转换为本地 Windows / POSIX 路径。"""
    raw = url2pathname(unquote(urlsplit(uri).path))
    if raw.startswith("/") and len(raw) > 2 and raw[2] == ":":
        raw = raw[1:]
    return raw


def http_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    verify_ssl: bool = True,
    retries: int = 3,
) -> requests.Response:
    """带退避重试的 HTTP GET，用于抵御站点 5xx / 429 与瞬时网络抖动。"""
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        **(headers or {}),
    }
    retryable = {408, 429, 500, 502, 503, 504}
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(
                url, headers=hdrs, timeout=timeout, allow_redirects=True, verify=verify_ssl
            )
            if resp.status_code in retryable and attempt < retries:
                time.sleep(0.8 * attempt)
                continue
            if resp.status_code == 403 and is_challenge_page(resp.text[:20000]):
                raise ChallengeError(f"{CHALLENGE_HINT}（{url}）")
            if not resp.ok:
                hint = "服务器临时故障，建议稍后重试" if resp.status_code >= 500 else "请检查地址或登录态"
                raise RuntimeError(
                    f"HTTP {resp.status_code}：{hint}（{url}）\n"
                    "若反复失败，可在浏览器 Ctrl+S 另存为「网页，单个文件（MHTML）」后粘贴本地路径。"
                )
            return resp
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.8 * attempt)
                continue
            raise RuntimeError(
                f"网络连接失败：{exc}（{url}）\n"
                "请检查网络，或改用浏览器另存的 MHTML 文件作为来源。"
            ) from exc
    raise RuntimeError(f"请求失败：{last_exc}（{url}）")


def load_source(
    raw: str,
    timeout: int = 20,
    cookie_header: str = "",
    verify_ssl: bool = True,
) -> SourceData:
    """根据输入内容自动识别来源类型并读取原始 HTML。"""
    raw = raw.strip().strip('"').strip("'")
    if not raw:
        raise ValueError("请输入网页 URL 或本地文件路径")
    if raw.lower().startswith("file:"):
        raw = file_uri_to_path(raw)

    if raw.startswith(("http://", "https://")):
        headers = {"Cookie": cookie_header.strip()} if cookie_header.strip() else None
        resp = http_get(raw, headers=headers, timeout=timeout, verify_ssl=verify_ssl)
        declared = None
        if resp.encoding and resp.encoding.lower() not in ("iso-8859-1", "ascii"):
            declared = resp.encoding
        elif resp.apparent_encoding:
            declared = resp.apparent_encoding
        html = _decode_bytes(resp.content, declared)
        return SourceData(
            html=html,
            base_url=resp.url,
            source_type="url",
            final_url=resp.url,
        )

    if raw.lstrip().startswith("<"):
        return SourceData(html=raw, base_url="", source_type="text")

    path = Path(raw)
    if not path.exists():
        raise FileNotFoundError(f"找不到文件：{path}")
    if not path.is_file():
        raise ValueError(f"不是有效文件：{path}")

    if path.suffix.lower() in (".mhtml", ".mht"):
        html, resources, base_url = parse_mhtml(path.read_bytes())
        if not html:
            raise ValueError("MHTML 中未找到 text/html 主体")
        return SourceData(
            html=html,
            base_url=base_url or path.as_uri(),
            resources=resources,
            source_type="mhtml",
            final_url=base_url,
        )

    data = path.read_bytes()
    return SourceData(
        html=_decode_bytes(data),
        base_url=path.as_uri(),
        source_type="html",
        final_url=path.as_uri(),
    )
