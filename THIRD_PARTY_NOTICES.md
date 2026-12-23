# 第三方组件许可声明 / Third-Party Notices

本项目（网页离线归档器 / OfflinePageArchiver）由作者原创代码与下列第三方开源组件构成。
本项目的 `MITNC-1.0` 许可**仅适用于作者原创部分**，不影响也不替代任何第三方组件的原始许可证；
第三方组件的版权与许可条件以其各自官方声明为准。

## 运行时依赖（随绿色版分发）

| 组件 | 版本 | 许可证 | 说明 |
|---|---|---|---|
| PySide6 / Qt | 6.12.1 | LGPL-3.0-only（可选 GPL-2.0-only / GPL-3.0-only） | Qt for Python 及随附 Qt 动态库；按 LGPL-3.0 要求保留许可声明并允许替换/重链接动态库 |
| Python 运行时 | 3.x | PSF-2.0 | 由 PyInstaller 打包的 Python 解释器与标准库 |
| requests | 2.34.2 | Apache-2.0 | HTTP 请求 |
| lxml | 6.2.1 | BSD-3-Clause | HTML/XML 解析 |
| readability-lxml | 0.9 | Apache-2.0 | 正文抽取 |
| trafilatura | 2.4.0 | Apache-2.0 | 元数据抽取与正文质量辅助（其 LICENSE 文件已随包附带） |
| Pillow | 13.0.0 | MIT-CMU (HPND) | 图片缩放与 WebP 压缩 |
| charset-normalizer | 3.5.3 | MIT | 编码嗅探 |
| certifi | 2026.11.20 | MPL-2.0 | CA 证书集 |
| idna | 3.22 | BSD-3-Clause | 域名解析 |
| urllib3 | 2.8.1 | MIT | requests 底层连接池 |
| dateparser | 1.5.1 | BSD-3-Clause | trafilatura 依赖 |
| htmldate | 1.11.0 | Apache-2.0 | trafilatura 依赖 |
| tzdata | 2026.6 | Apache-2.0 | 日期解析依赖 |

## 构建期工具（不随成品分发）

| 组件 | 版本 | 许可证 |
|---|---|---|
| PyInstaller | 6.22.3 | GPL-2.0-or-later with Bootloader Exception |
| altgraph | 0.17.5 | MIT |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |

## LGPL-3.0 合规说明

绿色版以动态链接方式携带 PySide6 / Qt 库。依据 LGPL-3.0 第 4 条，使用者可替换相应动态库或重新链接到修改后的库版本；
如需完整对应的 Qt/PySide6 源代码，请访问 <https://www.qt.io/download-open-source> 与 <https://pyside.org/> 获取官方源码包。
本声明文件与项目 `LICENSE` 文件均随绿色版一并分发。

## 第三方网站内容与站点规则

- `sites.json` 中的站点域名与 XPath 选择器仅描述公开网页结构，不含任何网站内容。
- 本项目**不附带**任何抓取自知乎、微信公众号、菜鸟教程等站点的真实文章内容或图片；
  仓库中的 `samples/demo.html` 为完全合成的测试数据。
- 使用者通过本工具归档的网页内容，其著作权归原作者或原网站所有，请仅作个人学习保存使用。
