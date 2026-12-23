"""网页离线归档器 - PySide6 图形界面入口。"""

from __future__ import annotations

import json
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from core.browser_assist import BrowserSession
from core.builder import build_archive, build_multi_archive, clean_title, resource_path, save_archive
from core.crawler import CrawlOptions, crawl_chapters, match_site_rule
from core.extractor import extract_content
from core.fetcher import SourceData, load_source

APP_NAME = "网页离线归档器"
APP_VERSION = "1.2.0"
APP_AUTHOR = "碳基二师兄"
APP_EMAIL = "463250855@QQ.COM"
APP_LICENSE = "MIT + NO CLAUDE License (MITNC-1.0)"
APP_ID = "TanjiErshixiong.OfflinePageArchiver.1"


def app_icon() -> QIcon | None:
    """读取随程序打包的图标，用于任务栏按钮与窗口标题栏。"""
    ico = resource_path("assets/icon.ico")
    return QIcon(str(ico)) if ico.exists() else None


def set_windows_app_id():
    """为进程设置独立 AppUserModelID，使任务栏使用本程序图标并独立分组。"""
    if sys.platform != "win32":
        return
    try:
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


@dataclass
class ArchiveOptions:
    source: str
    output_dir: Path
    inline_images: bool = True
    compress_images: bool = True
    max_image_kb: int = 300
    fetch_remote: bool = True
    use_site_rules: bool = True
    cookie_header: str = ""
    scope: str = "chapters"        # single | chapters
    render_mode: str = "auto"      # auto | static | browser
    max_chapters: int = 50
    virtual_time_budget: int = 5000
    browser_assist: bool = False


class ArchiveWorker(QThread):
    log = Signal(str)
    progress = Signal(int, int, str)
    succeeded = Signal(str, dict)
    failed = Signal(str)

    def __init__(self, opts: ArchiveOptions, parent=None):
        super().__init__(parent)
        self.opts = opts

    def run(self):
        try:
            o = self.opts
            raw = o.source.strip().strip('"').strip("'")
            if o.browser_assist and raw.startswith(("http://", "https://")):
                with BrowserSession(raw, log=self.log.emit) as sess:
                    src = SourceData(
                        html=sess.initial_dom,
                        base_url=raw,
                        source_type="url",
                        final_url=raw,
                    )
                    self._archive(src, sess)
            else:
                src = load_source(o.source, cookie_header=o.cookie_header)
                base = src.base_url or src.final_url
                if (
                    o.browser_assist
                    and src.source_type == "mhtml"
                    and base.startswith(("http://", "https://"))
                ):
                    self.log.emit("已从 MHTML 读取首页与目录，正在打开浏览器辅助会话抓取各章节…")
                    with BrowserSession(base, log=self.log.emit) as sess:
                        self._archive(src, sess)
                else:
                    self._archive(src, None)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}")

    def _archive(self, src: SourceData, sess: BrowserSession | None):
        try:
            o = self.opts
            self.log.emit(
                f"来源类型：{src.source_type} ｜ 原始长度：{len(src.html):,} 字符"
                + (f" ｜ MHTML 资源：{len(src.resources)} 项" if src.resources else "")
            )

            rule = match_site_rule(src.base_url or src.final_url, o.use_site_rules)
            self.log.emit(f"命中站点规则：{rule.get('name', '自定义规则')}" if rule else "未命中站点规则，使用通用正文抽取")

            self.log.emit("正在抽取首页正文与元数据…")
            result = extract_content(src.html, src.base_url, rule)
            for w in result.warnings:
                self.log.emit(f"[提示] {w}")
            self.log.emit(
                f"标题：{result.title} ｜ 正文 {result.char_count:,} 字 ｜ "
                f"图片 {result.image_count} 张 ｜ 标题层级 {len(result.toc)} 个"
            )

            if o.scope == "chapters":
                cropts = CrawlOptions(
                    max_chapters=o.max_chapters,
                    render_mode=o.render_mode,
                    virtual_time_budget=o.virtual_time_budget,
                    cookie_header=o.cookie_header or (sess.cookie_header if sess else ""),
                    use_site_rules=o.use_site_rules,
                    browser_session=sess,
                )
                chapters, disc, mode = crawl_chapters(
                    src, result, cropts, log=self.log.emit, progress=self.progress.emit
                )
                if len(chapters) >= 2:
                    self.log.emit(f"正在内联图片并合成 {len(chapters)} 章离线合集…")
                    doc_title = clean_title(result.title)
                    html, stats = build_multi_archive(
                        chapters,
                        title=doc_title,
                        source_url=src.base_url or src.final_url,
                        inline_images=o.inline_images,
                        compress_images=o.compress_images,
                        max_image_kb=o.max_image_kb,
                        fetch_remote=o.fetch_remote,
                    )
                    out = save_archive(html, o.output_dir, doc_title)
                    size_mb = out.stat().st_size / 1024 / 1024
                    self.log.emit(
                        f"完成：{out.name}（{size_mb:.2f} MB，{stats['chapters']} 章，"
                        f"内联 {stats['inlined']} 张，未内联 {stats['failed_images']} 张，"
                        f"目录来源 {mode}）"
                    )
                    self.succeeded.emit(str(out), stats)
                    return
                self.log.emit("未发现多章节目录（或仅 1 章），已按单页模式继续归档")

            self.log.emit("正在内联图片并套用离线模板…")
            html, stats = build_archive(
                result,
                source_url=src.base_url or src.final_url,
                resources=src.resources,
                base_url=src.base_url,
                inline_images=o.inline_images,
                compress_images=o.compress_images,
                max_image_kb=o.max_image_kb,
                fetch_remote=o.fetch_remote,
            )
            out = save_archive(html, o.output_dir, result.title)
            size_mb = out.stat().st_size / 1024 / 1024
            self.log.emit(
                f"完成：{out.name}（{size_mb:.2f} MB，内联 {stats['inlined']} 张，"
                f"未内联 {stats['failed_images']} 张）"
            )
            self.succeeded.emit(str(out), stats)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        icon = app_icon()
        if icon:
            self.setWindowIcon(icon)
        self.resize(940, 720)
        self.worker: ArchiveWorker | None = None
        self.last_output = ""
        self.config_path = Path(__file__).resolve().parent / "config.json"
        self.config = self._load_config()
        self._build_ui()
        self._apply_config()

    def _load_config(self) -> dict:
        default = {
            "output_dir": str(Path.home() / "Desktop" / "网页离线归档"),
            "inline_images": True,
            "compress_images": True,
            "max_image_kb": 300,
            "fetch_remote": True,
            "use_site_rules": True,
            "scope": "chapters",
            "render_mode": "auto",
            "max_chapters": 50,
            "browser_assist": False,
        }
        try:
            return {**default, **json.loads(self.config_path.read_text(encoding="utf-8"))}
        except Exception:
            return default

    def _save_config(self):
        data = {
            "output_dir": self.outEdit.text().strip(),
            "inline_images": self.chkInline.isChecked(),
            "compress_images": self.chkCompress.isChecked(),
            "max_image_kb": self.spinKb.value(),
            "fetch_remote": self.chkRemote.isChecked(),
            "use_site_rules": self.chkRules.isChecked(),
            "scope": self.cmbScope.currentData(),
            "render_mode": self.cmbRender.currentData(),
            "max_chapters": self.spinChapters.value(),
            "browser_assist": self.chkAssist.isChecked(),
        }
        try:
            self.config_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)

        title = QLabel(APP_NAME)
        title.setFont(QFont("Microsoft YaHei UI", 16, QFont.Weight.Bold))
        subtitle = QLabel("粘贴网页 URL 或浏览器另存的 .html / .mhtml 路径，生成单文件离线阅读 HTML")
        subtitle.setStyleSheet("color:#666;")
        v.addWidget(title)
        v.addWidget(subtitle)

        input_box = QGroupBox("来源")
        il = QHBoxLayout(input_box)
        self.srcEdit = QLineEdit()
        self.srcEdit.setPlaceholderText("https://…  或  D:\\…\\article.mhtml")
        self.srcEdit.returnPressed.connect(self.start)
        btn_browse = QPushButton("浏览文件…")
        btn_browse.clicked.connect(self.pick_source)
        il.addWidget(self.srcEdit, 1)
        il.addWidget(btn_browse)
        v.addWidget(input_box)

        opt_box = QGroupBox("导出选项")
        ol = QVBoxLayout(opt_box)

        row0 = QHBoxLayout()
        row0.addWidget(QLabel("归档范围"))
        self.cmbScope = QComboBox()
        self.cmbScope.addItem("单页", "single")
        self.cmbScope.addItem("按目录抓取多页", "chapters")
        row0.addWidget(self.cmbScope)
        row0.addSpacing(14)
        row0.addWidget(QLabel("渲染方式"))
        self.cmbRender = QComboBox()
        self.cmbRender.addItem("自动（静态优先）", "auto")
        self.cmbRender.addItem("仅静态", "static")
        self.cmbRender.addItem("强制浏览器渲染", "browser")
        row0.addWidget(self.cmbRender)
        row0.addSpacing(14)
        row0.addWidget(QLabel("最大章节"))
        self.spinChapters = QSpinBox()
        self.spinChapters.setRange(2, 300)
        self.spinChapters.setSingleStep(10)
        row0.addWidget(self.spinChapters)
        row0.addStretch(1)
        ol.addLayout(row0)

        row1 = QHBoxLayout()
        self.chkInline = QCheckBox("内联图片到 HTML")
        self.chkCompress = QCheckBox("压缩大图（WebP）")
        self.chkRemote = QCheckBox("允许联网补抓图片")
        self.chkRules = QCheckBox("启用站点规则")
        for c in (self.chkInline, self.chkCompress, self.chkRemote, self.chkRules):
            row1.addWidget(c)
        row1.addStretch(1)
        ol.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("图片阈值"))
        self.spinKb = QSpinBox()
        self.spinKb.setRange(50, 2000)
        self.spinKb.setSingleStep(50)
        self.spinKb.setSuffix(" KB")
        row2.addWidget(self.spinKb)
        row2.addSpacing(20)
        row2.addWidget(QLabel("输出目录"))
        self.outEdit = QLineEdit()
        btn_out = QPushButton("选择…")
        btn_out.clicked.connect(self.pick_output)
        row2.addWidget(self.outEdit, 1)
        row2.addWidget(btn_out)
        ol.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Cookie（可选，仅 URL 模式）"))
        self.cookieEdit = QLineEdit()
        self.cookieEdit.setPlaceholderText("遇到登录墙时，可粘贴浏览器请求头中的 Cookie")
        row3.addWidget(self.cookieEdit, 1)
        ol.addLayout(row3)

        row4 = QHBoxLayout()
        self.chkAssist = QCheckBox("浏览器辅助（人机验证）")
        self.chkAssist.setToolTip(
            "勾选后由本机 Chrome / Edge 打开页面，完成 Cloudflare 等安全验证后复用同一会话逐章抓取；"
            "粘贴 MHTML 时同样可用"
        )
        row4.addWidget(self.chkAssist)
        hint = QLabel("适用于人机验证 / 登录态站点；URL 与 MHTML 来源均支持，运行时弹出浏览器窗口")
        hint.setStyleSheet("color:#777;")
        row4.addWidget(hint)
        row4.addStretch(1)
        ol.addLayout(row4)
        v.addWidget(opt_box)

        actions = QHBoxLayout()
        self.btnRun = QPushButton("生成离线 HTML")
        self.btnRun.setMinimumHeight(40)
        self.btnRun.setStyleSheet(
            "QPushButton{background:#a43728;color:#fff;border:none;border-radius:6px;font-weight:600;font-size:14px;}"
            "QPushButton:hover{background:#8d2d20;}"
            "QPushButton:disabled{background:#b9b0a1;}"
        )
        self.btnRun.clicked.connect(self.start)
        self.btnOpen = QPushButton("打开生成的文件")
        self.btnOpen.setEnabled(False)
        self.btnOpen.clicked.connect(self.open_last)
        self.btnFolder = QPushButton("打开输出目录")
        self.btnFolder.clicked.connect(self.open_folder)
        self.btnClear = QPushButton("清空日志")
        self.btnClear.clicked.connect(lambda: self.logView.clear())
        self.btnAbout = QPushButton("说明")
        self.btnAbout.clicked.connect(self.show_about)
        actions.addWidget(self.btnRun, 2)
        actions.addWidget(self.btnOpen)
        actions.addWidget(self.btnFolder)
        actions.addWidget(self.btnClear)
        actions.addWidget(self.btnAbout)
        v.addLayout(actions)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        v.addWidget(self.progress)

        self.logView = QPlainTextEdit()
        self.logView.setReadOnly(True)
        self.logView.setStyleSheet(
            "QPlainTextEdit{background:#1f1e1b;color:#e6dfd2;border:1px solid #464036;"
            "border-radius:6px;font-family:Consolas,'Microsoft YaHei UI';font-size:12px;padding:8px;}"
        )
        v.addWidget(self.logView, 1)

    def _apply_config(self):
        c = self.config
        self.outEdit.setText(str(c.get("output_dir", "")))
        self.chkInline.setChecked(bool(c.get("inline_images", True)))
        self.chkCompress.setChecked(bool(c.get("compress_images", True)))
        self.spinKb.setValue(int(c.get("max_image_kb", 300)))
        self.chkRemote.setChecked(bool(c.get("fetch_remote", True)))
        self.chkRules.setChecked(bool(c.get("use_site_rules", True)))
        self._set_combo(self.cmbScope, c.get("scope", "chapters"))
        self._set_combo(self.cmbRender, c.get("render_mode", "auto"))
        self.spinChapters.setValue(int(c.get("max_chapters", 50)))
        self.chkAssist.setChecked(bool(c.get("browser_assist", False)))

    @staticmethod
    def _set_combo(combo: QComboBox, value: str):
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def log(self, text: str):
        self.logView.appendPlainText(text)

    def on_progress(self, done: int, total: int, title: str):
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"%v/%m · {title[:24]}")

    def pick_source(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地网页文件", "", "网页文件 (*.html *.htm *.mhtml *.mht);;所有文件 (*.*)"
        )
        if path:
            self.srcEdit.setText(path)

    def pick_output(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", self.outEdit.text().strip())
        if path:
            self.outEdit.setText(path)

    def start(self):
        if self.worker and self.worker.isRunning():
            return
        source = self.srcEdit.text().strip()
        if not source:
            QMessageBox.warning(self, "缺少来源", "请先粘贴网页 URL 或本地文件路径")
            return
        out_dir = Path(self.outEdit.text().strip() or str(Path.home() / "Desktop" / "网页离线归档"))
        opts = ArchiveOptions(
            source=source,
            output_dir=out_dir,
            inline_images=self.chkInline.isChecked(),
            compress_images=self.chkCompress.isChecked(),
            max_image_kb=self.spinKb.value(),
            fetch_remote=self.chkRemote.isChecked(),
            use_site_rules=self.chkRules.isChecked(),
            cookie_header=self.cookieEdit.text().strip(),
            scope=self.cmbScope.currentData(),
            render_mode=self.cmbRender.currentData(),
            max_chapters=self.spinChapters.value(),
            browser_assist=self.chkAssist.isChecked(),
        )
        self._save_config()
        self.btnRun.setEnabled(False)
        self.btnOpen.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress.setFormat("")
        self.logView.clear()
        self.log(f"开始处理：{source}")
        self.worker = ArchiveWorker(opts)
        self.worker.log.connect(self.log)
        self.worker.progress.connect(self.on_progress)
        self.worker.succeeded.connect(self.on_success)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def on_success(self, path: str, stats: dict):
        self.last_output = path
        self.btnRun.setEnabled(True)
        self.btnOpen.setEnabled(True)
        self.progress.setVisible(False)
        reply = QMessageBox.question(
            self, "生成完成", f"已生成离线 HTML：\n{path}\n\n是否立即用浏览器打开？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def on_failed(self, message: str):
        self.btnRun.setEnabled(True)
        self.progress.setVisible(False)
        self.log(f"[失败] {message}")
        QMessageBox.warning(self, "处理失败", message.splitlines()[0])

    def open_last(self):
        if self.last_output and Path(self.last_output).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_output))

    def open_folder(self):
        folder = Path(self.outEdit.text().strip())
        if folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            QMessageBox.information(self, "提示", "输出目录尚不存在，请先生成一次")

    def show_about(self):
        info = (
            f"<h3>{APP_NAME} v{APP_VERSION}</h3>"
            "<p><b>免责声明</b>：本工具仅限于个人学习、保存互联网公开资料使用。"
            "请遵守目标网站服务条款及相关著作权法律法规，不得用于批量抓取受版权保护内容、"
            "绕过付费墙或访问控制；使用本工具产生的任何后果由使用者自行承担。</p>"
            f"<p><b>开源声明</b>：本项目采用 {APP_LICENSE} 协议公开发布（源码可分发，"
            "排除条款详见仓库 LICENSE 文件）；所依赖第三方组件按其各自许可证分发，"
            "详见 THIRD_PARTY_NOTICES.md。本项目不属于 OSI 认定的开源软件。</p>"
            f"<p><b>作者</b>：{APP_AUTHOR}<br><b>邮箱</b>：{APP_EMAIL}</p>"
        )
        QMessageBox.about(self, f"说明 · {APP_NAME} v{APP_VERSION}", info)


def main():
    set_windows_app_id()
    QApplication.setStyle("Fusion")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    icon = app_icon()
    if icon:
        app.setWindowIcon(icon)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
