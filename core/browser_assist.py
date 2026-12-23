"""浏览器辅助会话：启动本机有头 Chrome/Edge，完成人机验证后复用页面 DOM 与 Cookie。

仅使用 Python 标准库实现最小 CDP（WebSocket）客户端，不引入新依赖、不打包浏览器。
用于 Cloudflare 等启用人机验证的站点：由用户在弹出的浏览器窗口中完成验证，
程序随后读取渲染后 DOM 并沿用该浏览器会话逐章抓取。
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from urllib.parse import urlsplit

from .fetcher import CHALLENGE_HINT, USER_AGENT, ChallengeError, is_challenge_page
from .renderer import find_browser


class CDPClient:
    """最小 RFC6455 WebSocket 客户端，满足 CDP JSON-RPC 通信需求。"""

    def __init__(self, ws_url: str, timeout: float = 30.0):
        u = urlsplit(ws_url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {u.path or '/'} HTTP/1.1\r\n"
            f"Host: {u.hostname}:{u.port or 80}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket 握手失败：连接提前关闭")
            buf += chunk
        head, self._buf = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise RuntimeError("CDP WebSocket 握手失败")
        self._id = 0

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("CDP 连接已关闭")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header = bytes([0x80 | opcode, 0x80 | n])
        elif n < 65536:
            header = bytes([0x80 | opcode, 0x80 | 126]) + struct.pack("!H", n)
        else:
            header = bytes([0x80 | opcode, 0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def _read_frame(self) -> str | None:
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            payload = self._recv_exact(length)
            if opcode == 0x8:
                raise RuntimeError("CDP 连接已关闭")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x1:
                return payload.decode("utf-8", errors="replace")

    def call(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        self.sock.settimeout(timeout)
        self._id += 1
        request_id = self._id
        payload = json.dumps({"id": request_id, "method": method, "params": params or {}}).encode("utf-8")
        self._send_frame(0x1, payload)
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = self._read_frame()
            if not msg:
                continue
            data = json.loads(msg)
            if data.get("id") != request_id:
                continue
            if "error" in data:
                raise RuntimeError(f"CDP {method} 失败：{data['error']}")
            return data.get("result", {})
        raise TimeoutError(f"CDP {method} 超时（{timeout:.0f} 秒）")

    def evaluate(self, expression: str, timeout: float = 30.0):
        res = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"CDP 脚本执行失败：{res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BrowserSession:
    """有头浏览器辅助会话；用 with 语句管理生命周期。"""

    def __init__(self, start_url: str, log=None, timeout: int = 180):
        self.start_url = start_url
        self.log = log or (lambda _text: None)
        self.timeout = timeout
        self.proc: subprocess.Popen | None = None
        self.profile: str | None = None
        self.cdp: CDPClient | None = None
        self.cookie_header: str = ""
        self.initial_dom: str = ""

    def _wait_target(self, port: int, host: str, timeout: int = 30) -> str:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as resp:
                    targets = json.load(resp)
                for t in targets:
                    if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                        if not host or host in (t.get("url") or ""):
                            return t["webSocketDebuggerUrl"]
            except Exception:
                pass
            time.sleep(0.4)
        raise RuntimeError("未能连接辅助浏览器调试端口")

    def _cookies(self) -> str:
        if not self.cdp:
            return ""
        try:
            host = urlsplit(self.start_url).hostname or ""
            res = self.cdp.call(
                "Network.getCookies", {"urls": [f"https://{host}/", f"http://{host}/"]}
            )
            return "; ".join(f"{c['name']}={c['value']}" for c in res.get("cookies", []))
        except Exception:
            return ""

    def wait_ready(self, expected_url: str = "") -> str:
        """等待页面脱离人机验证并返回渲染后 DOM。"""
        if not self.cdp:
            raise RuntimeError("浏览器辅助会话尚未启动")
        deadline = time.time() + self.timeout
        last_title = ""
        while time.time() < deadline:
            try:
                dom = self.cdp.evaluate("document.documentElement.outerHTML", timeout=15)
                title = str(self.cdp.evaluate("document.title", timeout=10) or "")
                if title and title != last_title:
                    last_title = title
                    self.log(f"  [浏览器辅助] 页面状态：{title[:60]}")
                if (
                    dom
                    and not is_challenge_page(dom)
                    and title
                    and "稍候" not in title
                    and "just a moment" not in title.lower()
                ):
                    self.cookie_header = self._cookies()
                    return dom
            except Exception:
                pass
            time.sleep(1.0)
        raise ChallengeError(
            f"等待浏览器人机验证超时（{self.timeout} 秒）。{CHALLENGE_HINT}"
        )

    def fetch_page(self, url: str) -> str:
        """在已通过验证的浏览器会话中导航到目标页，返回渲染后 DOM。"""
        if not self.cdp:
            raise RuntimeError("浏览器辅助会话尚未启动")
        self.cdp.call("Page.navigate", {"url": url}, timeout=20)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                href = str(self.cdp.evaluate("location.href", timeout=8) or "")
                if href.rstrip("/") == url.rstrip("/") or href.startswith(url):
                    break
            except Exception:
                pass
            time.sleep(0.3)
        return self.wait_ready(url)

    def __enter__(self) -> "BrowserSession":
        browser = find_browser()
        if not browser:
            raise RuntimeError("未找到本机 Chrome 或 Edge，无法启用浏览器辅助模式")
        self.profile = tempfile.mkdtemp(prefix="opa_assist_")
        port = _free_port()
        host = urlsplit(self.start_url).hostname or ""
        cmd = [
            browser,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={self.profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--window-size=1366,768",
            "--lang=zh-CN",
            f"--user-agent={USER_AGENT}",
            self.start_url,
        ]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = self._wait_target(port, host)
        self.cdp = CDPClient(ws_url)
        self.cdp.call("Page.enable")
        self.cdp.call("Network.enable")
        self.log("已打开浏览器辅助窗口；若出现安全验证，请在窗口中完成后等待程序自动继续…")
        self.initial_dom = self.wait_ready(self.start_url)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.cdp:
            self.cdp.close()
            self.cdp = None
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        if self.profile:
            shutil.rmtree(self.profile, ignore_errors=True)
            self.profile = None
