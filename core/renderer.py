"""调用本机已安装的 Chrome / Edge 无头模式渲染 JS 页面，不打包浏览器。"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .fetcher import CHALLENGE_HINT, USER_AGENT, ChallengeError, is_challenge_page

CANDIDATE_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
]

_browser_cache: str | None = None


def find_browser() -> str | None:
    """探测本机 Chrome / Edge，返回可执行文件路径；找不到返回 None。"""
    global _browser_cache
    if _browser_cache and Path(_browser_cache).is_file():
        return _browser_cache
    for path in CANDIDATE_PATHS:
        if path and Path(path).is_file():
            _browser_cache = path
            return path
    for name in ("chrome.exe", "msedge.exe"):
        found = shutil.which(name)
        if found:
            _browser_cache = found
            return found
    return None


def render_dom(
    url: str,
    timeout: int = 35,
    virtual_time_budget: int = 5000,
    user_agent: str | None = None,
) -> str:
    """无头渲染目标 URL 并返回最终 DOM；失败时抛出 RuntimeError。"""
    browser = find_browser()
    if not browser:
        raise RuntimeError(
            "未找到本机 Chrome 或 Edge，无法渲染动态目录；"
            "可改用浏览器「另存为 MHTML」后粘贴文件路径"
        )

    profile = tempfile.mkdtemp(prefix="opa_render_")
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-networking",
        f"--user-agent={user_agent or USER_AGENT}",
        f"--user-data-dir={profile}",
        f"--virtual-time-budget={max(1000, int(virtual_time_budget))}",
        "--dump-dom",
        url,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=max(10, int(timeout)),
            check=False,
        )
        dom = proc.stdout.decode("utf-8", errors="replace").strip()
        if not dom.lstrip().lower().startswith(("<!doctype", "<html")):
            err = proc.stderr.decode("utf-8", errors="replace").strip()[-400:]
            raise RuntimeError(f"无头渲染未返回 HTML：{err or '输出为空'}")
        if is_challenge_page(dom):
            raise ChallengeError(f"无头渲染被人机验证拦截。{CHALLENGE_HINT}")
        return dom
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"无头渲染超时（{timeout} 秒）") from exc
    finally:
        shutil.rmtree(profile, ignore_errors=True)
