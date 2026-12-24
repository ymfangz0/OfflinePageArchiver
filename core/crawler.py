"""目录发现、静态/动态自动分流与多章节批量抓取。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urldefrag

from .builder import resource_path
from .discovery import DiscoveryResult, discover_chapters
from .extractor import ExtractResult, extract_content
from .fetcher import CHALLENGE_HINT, ChallengeError, SourceData, file_uri_to_path, is_challenge_page, load_source
from .renderer import find_browser, render_dom


@dataclass
class CrawledChapter:
    result: ExtractResult
    url: str
    resources: dict[str, bytes] = field(default_factory=dict)
    base_url: str = ""
    source_type: str = "url"
    rendered: bool = False


@dataclass
class CrawlOptions:
    max_chapters: int = 50
    render_mode: str = "auto"  # auto | static | browser
    virtual_time_budget: int = 5000
    delay: float = 0.15
    cookie_header: str = ""
    use_site_rules: bool = True
    browser_session: object | None = None


def _noop(*_args, **_kwargs):
    pass


def match_site_rule(url: str, use_rules: bool = True) -> dict | None:
    """按域名后缀匹配 sites.json 中的站点规则。"""
    if not use_rules or not url:
        return None
    path = resource_path("sites.json")
    if not path.exists():
        return None
    try:
        rules = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    host = (urlsplit(url).hostname or "").lower()
    for domain, rule in rules.items():
        d = domain.lower()
        if host == d or host.endswith("." + d):
            return rule
    return None


def _local_path(url: str) -> str:
    """将 file:// URL 转换为本地路径，供 load_source 使用。"""
    return file_uri_to_path(url) if urlsplit(url).scheme == "file" else url


def _is_spa_route(url: str, start_url: str) -> bool:
    """判断是否为前端路由（fragment 承载章节内容，HTTP 请求拿不到）。"""
    a, b = urlsplit(url), urlsplit(start_url)
    if not a.fragment:
        return False
    frag = a.fragment
    return frag.startswith("/") or "?" in frag or (frag != b.fragment and a.path == b.path)


def _load_one(
    url: str,
    opts: CrawlOptions,
    rule: dict | None,
    log,
) -> tuple[SourceData, ExtractResult, bool]:
    """抓取并抽取单章；正文过短时在无头渲染可用时自动降级重试。"""
    sess = opts.browser_session
    if sess is not None:
        log(f"  [浏览器辅助] 正在打开章节：{url}")
        src = SourceData(
            html=sess.fetch_page(url, scroll_load=True),
            base_url=url,
            source_type="url",
            final_url=url,
        )
        ch_rule = rule if rule else match_site_rule(url, opts.use_site_rules)
        res = extract_content(src.html, src.base_url, ch_rule)
        return src, res, True

    src = load_source(_local_path(url), cookie_header=opts.cookie_header, timeout=20)
    ch_rule = rule if rule else match_site_rule(src.base_url or src.final_url, opts.use_site_rules)
    res = extract_content(src.html, src.base_url, ch_rule)
    rendered = False

    allow_browser = opts.render_mode in ("auto", "browser")
    if res.char_count < 80 and allow_browser and find_browser():
        try:
            dom = render_dom(url, virtual_time_budget=opts.virtual_time_budget)
            res2 = extract_content(dom, url, ch_rule)
            if res2.char_count > res.char_count:
                res = res2
                rendered = True
                log(f"  [降级渲染] {res.title}（{res.char_count} 字）")
        except ChallengeError:
            raise
        except Exception as exc:
            log(f"  [提示] 降级渲染未成功：{exc}")
    return src, res, rendered


def crawl_chapters(
    start_source: SourceData,
    main_result: ExtractResult,
    opts: CrawlOptions,
    log=_noop,
    progress=_noop,
) -> tuple[list[CrawledChapter], DiscoveryResult, str]:
    """
    发现目录并批量抓取全部章节。
    返回 (章节列表, 最终目录发现结果, 目录来源模式 static|browser|none)。
    """
    start_url = urldefrag(start_source.base_url or start_source.final_url)[0]
    if is_challenge_page(start_source.html):
        raise ChallengeError(CHALLENGE_HINT)
    rule = match_site_rule(start_url, opts.use_site_rules)
    disc = discover_chapters(start_source.html, start_url, rule)
    log(f"静态目录探测：{disc.reason}（{disc.used_source}）")
    mode = "static" if disc.found else "none"

    # 辅助会话已自带真实浏览器渲染能力，此时不再启动独立无头进程（其指纹会再次触发挑战）
    allow_browser = (
        opts.render_mode in ("auto", "browser")
        and bool(find_browser())
        and opts.browser_session is None
    )
    force_browser = opts.render_mode == "browser" and opts.browser_session is None

    if (force_browser or (not disc.found and allow_browser)) and (
        start_url.startswith(("http://", "https://")) or start_url.startswith("file:")
    ):
        try:
            dom = (
                opts.browser_session.fetch_page(start_url)
                if opts.browser_session
                else render_dom(start_url, virtual_time_budget=opts.virtual_time_budget)
            )
            disc_r = discover_chapters(dom, start_url, rule)
            log(f"无头渲染目录探测：{disc_r.reason}")
            if force_browser or not disc.found:
                disc = disc_r
                mode = "browser" if disc.found else "none"
        except ChallengeError:
            raise
        except Exception as exc:
            log(f"[提示] 无头渲染首页失败：{exc}")

    if not disc.found:
        log("未识别到多章节目录，将按单页模式归档")
        return [], disc, "none"

    chapters = disc.chapters[: max(1, opts.max_chapters)]
    if len(disc.chapters) > len(chapters):
        log(f"章节数超过上限，已截取前 {len(chapters)} 章（上限 {opts.max_chapters}）")
    log(f"目录来源：{'浏览器渲染' if mode == 'browser' else '静态 HTML'}，共 {len(chapters)} 章")

    out: list[CrawledChapter] = []
    total = len(chapters)
    consecutive_challenges = 0
    challenge_limit = 2 if opts.browser_session is not None else 3
    for idx, ch in enumerate(chapters, 1):
        try:
            if urldefrag(ch.url)[0] == start_url and not _is_spa_route(ch.url, start_url):
                item = CrawledChapter(
                    result=main_result,
                    url=ch.url,
                    resources=start_source.resources,
                    base_url=start_source.base_url,
                    source_type=start_source.source_type,
                )
            elif _is_spa_route(ch.url, start_url) and opts.render_mode != "static" and (
                opts.browser_session is not None or find_browser()
            ):
                dom = (
                    opts.browser_session.fetch_page(ch.url)
                    if opts.browser_session
                    else render_dom(ch.url, virtual_time_budget=opts.virtual_time_budget)
                )
                ch_rule = match_site_rule(ch.url, opts.use_site_rules)
                res = extract_content(dom, ch.url, ch_rule)
                item = CrawledChapter(
                    result=res, url=ch.url, base_url=ch.url, source_type="url", rendered=True
                )
            else:
                src, res, rendered = _load_one(ch.url, opts, rule, log)
                item = CrawledChapter(
                    result=res,
                    url=ch.url,
                    resources=src.resources,
                    base_url=src.base_url,
                    source_type=src.source_type,
                    rendered=rendered,
                )
            out.append(item)
            consecutive_challenges = 0
            progress(idx, total, ch.title)
            log(f"[{idx}/{total}] {ch.title} · {item.result.char_count:,} 字" +
                ("（渲染）" if item.rendered else ""))
            for w in item.result.warnings:
                log(f"  [提示] {w}")
        except ChallengeError:
            consecutive_challenges += 1
            if start_source.source_type == "mhtml" and opts.browser_session is None:
                log(
                    f"[{idx}/{total}] 章节「{ch.title}」被站点人机验证拦截，已停止批量抓取。"
                )
                log(
                    "MHTML 仅保存了首页内容，其余章节仍需联网读取；"
                    "请勾选「浏览器辅助（人机验证）」后重试，程序将复用同一浏览器会话逐章抓取。"
                )
                progress(idx, total, ch.title)
                break
            if consecutive_challenges >= challenge_limit:
                log(
                    f"[{idx}/{total}] 连续 {consecutive_challenges} 章被站点人机验证拦截，"
                    "已停止后续抓取，避免无意义重试。"
                )
                log(
                    "请勾选「浏览器辅助（人机验证）」并在弹出的浏览器中完成一次验证；"
                    "若仍反复验证，可将各章另存 MHTML 后逐份归档。"
                )
                progress(idx, total, ch.title)
                break
            log(f"[{idx}/{total}] 跳过「{ch.title}」：站点人机验证拦截；可改用浏览器辅助")
            progress(idx, total, ch.title)
        except Exception as exc:
            log(f"[{idx}/{total}] 跳过「{ch.title}」：{type(exc).__name__}: {exc}")
            progress(idx, total, ch.title)
        if opts.delay > 0 and idx < total:
            time.sleep(opts.delay)

    return out, disc, mode
