# 网页离线归档器 · OfflinePageArchiver

将网页 URL 或浏览器另存的本地网页文件，整理为**单个可离线阅读的 HTML 文件**：保留正文、标题层级、表格、代码块与图片（内联为 data URL），自动生成可点击的目录、全文检索、字号与日/夜主题切换。

- 当前版本：**v1.3.0**
- 作者：**碳基二师兄** ｜ 邮箱：**463250855@QQ.COM**
- 许可：**MIT + NO CLAUDE License (MITNC-1.0)**，详见 [LICENSE](LICENSE)
- 第三方许可：[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

> **免责声明**：本工具仅限于个人学习、保存互联网公开资料使用。请遵守目标网站服务条款与著作权法律法规，不得用于批量抓取受版权保护内容、绕过付费墙或访问控制；使用本工具产生的任何后果由使用者自行承担。

---

## 一、功能特性

| 能力 | 说明 |
|---|---|
| 多入口来源 | 粘贴 `http(s)://` URL、本地 `.html` / `.htm`、浏览器另存的 `.mhtml` / `.mht`，或直接粘贴 HTML 片段 |
| 单文件多章节 | 识别教程侧栏目录，按目录逐章抓取并合并为一个 HTML；左侧「章节 → 小节」两级目录均可点击跳转，正文内链自动改写为 `#lec-N` 内部锚点 |
| 静态/动态自动分流 | 默认「自动（静态优先）」：先对静态 HTML 做目录质量评分（数量、路径一致性、容器特征、锚文本质量），未达标则调用本机已安装的 Chrome/Edge 无头渲染获取 DOM；也可手动切「仅静态」或「强制浏览器渲染」 |
| 正文抽取保真 | `readability-lxml` 保留 HTML 结构 + `trafilatura` 补元数据；噪声 XPath 过滤；表格、`<pre>` 代码块按原文指纹回补；清除原站延迟显示样式（`visibility:hidden` / `opacity:0`） |
| 特殊形态支持 | 部分图文站点的「图片轮播消息」从页面 JS 元数据按原顺序展开为纵向图文；懒加载 `data-src` 归一化 |
| 图片内联与压缩 | 图片按文档顺序下载并转 base64 内联；超过阈值自动缩放转 WebP；支持从 MHTML 资源表直接取图，无需联网 |
| 离线阅读体验 | 侧栏目录与滚动高亮、全文检索高亮、字号调节、日/夜主题、阅读进度条、返回顶部、打印样式 |
| 绿色便携 | PyInstaller onedir 打包，解压即用，不写注册表；配置保存在程序目录 `config.json` |
| 任务栏图标 | 使用 `assets/icon.ico` 并设置独立 AppUserModelID，Windows 任务栏独立分组显示 |
| 浏览器辅助验证 | 勾选后由本机 Chrome/Edge 打开页面，用户完成 Cloudflare 等人机验证后，程序复用同一浏览器会话逐章抓取；URL 与 MHTML 来源均适用，纯标准库 CDP 客户端，不增加依赖 |
| 可见正文还原 | 针对段落乱序、隐藏副本与滚动分段加载的站点，辅助会话自动滚动加载并按实际可见节点还原阅读顺序，过滤隐藏副本与句子级水印注入 |

---

## 二、快速开始

### 方式 1：Windows 绿色版（推荐）

1. 从 [Releases](https://github.com/ymfangz0/OfflinePageArchiver/releases) 下载并解压对应版本的 `OfflinePageArchiver-v1.3.0-win64.zip`（或自行按第四节构建）。
2. 双击 `OfflinePageArchiver.exe`。
3. 在「来源」框粘贴网页 URL 或本地文件路径，点击「生成离线 HTML」。
4. 完成后可选择立即用浏览器打开；输出目录默认在桌面 `网页离线归档`，可在界面中修改。

### 方式 2：源码运行

```bash
python -m pip install -r requirements.txt
python main.py
```

> 动态目录渲染分支会探测本机已安装的 Chrome 或 Edge 并调用 `--headless=new --dump-dom`，**不会打包浏览器**，绿色版体积不变。

---

## 三、界面选项说明

| 选项 | 含义 |
|---|---|
| 归档范围 | `单页`：只归档当前页；`按目录抓取多页`（默认）：自动发现目录并合并多章节 |
| 渲染方式 | `自动（静态优先）`：先静态评分，不足时启用本机浏览器无头渲染；`仅静态`：不调用浏览器；`强制浏览器渲染`：始终用浏览器渲染首页 |
| 最大章节 | 单次归档上限，默认 50，范围 2–300，防止误抓整站 |
| 内联图片到 HTML | 把图片转为 data URL 写入单文件；关闭则保留外链（离线不显示） |
| 压缩大图（WebP） | 超过「图片阈值」的图片自动缩放转 WebP，降低文件体积 |
| 允许联网补抓图片 | 对未内联图片发起远端补抓；仅处理 MHTML 时建议关闭 |
| 启用站点规则 | 使用 `sites.json` 中的站点专属 XPath 规则；关闭则纯通用抽取 |
| 图片阈值 | 触发压缩的体积阈值，默认 300 KB |
| Cookie（可选） | 遇到登录墙时可粘贴浏览器请求头 Cookie；**仅在 URL 模式下生效，不会写入配置文件** |
| 浏览器辅助（人机验证） | 适用于 Cloudflare 等启用安全验证的站点；URL 与 MHTML 来源均支持，运行时弹出浏览器窗口，完成验证后程序自动继续抓取并逐章复用该会话 |
| 说明 | 查看版本号、免责声明、开源声明与作者联系方式 |

---

## 四、构建绿色版

在 Windows 上执行：

```bash
python -m pip install -r requirements.txt
python build.py
```

构建结果位于 `dist/OfflinePageArchiver/`，整个目录拷贝即可使用。若构建时旧版程序正在运行，新版会暂存到 `dist/OfflinePageArchiver_new_<时间戳>/`，关闭旧程序后执行 `python build.py --swap` 完成替换，旧版自动备份为 `*_backup_*`。

---

## 五、常见问题

| 现象 | 原因与处理 |
|---|---|
| 生成文件目录在、正文空白 | 原站通过脚本控制显示（如 `visibility:hidden` / `opacity:0`）；程序已自动清除隐藏样式，若仍异常可切换「强制浏览器渲染」 |
| 图片轮播内容抓不到 | 图片数据存放在页面 JS 元数据中，程序已支持按原顺序展开；若站点改版请更新 `core/carousel.py` |
| HTTP 403 / 登录墙 / 仅看到登录页 | 独立程序不继承浏览器 Cookie；在浏览器按 `Ctrl+S` 另存为「网页，单个文件（.mhtml）」，把本地路径粘贴进程序即可 |
| 目录识别不全或误判 | 调整「渲染方式」；或在 `sites.json` 中为该站点补充 `nav_xpaths`、`url_prefix`、`content_xpath` |
| 偶发 HTTP 500 / 超时 | `core/fetcher.py` 已对 408/429/5xx 自动退避重试 3 次；持续失败时改用 MHTML 入口 |
| 文件体积过大 | 调低「图片阈值」或取消「内联图片到 HTML」 |
| 提示「Cloudflare 人机验证」或页面显示「请稍候…」 | 勾选「浏览器辅助（人机验证）」并在弹出的窗口中完成一次验证，程序将复用同一浏览器会话逐章抓取；粘贴 MHTML 来源时也建议同时勾选该项，以复用验证会话抓取目录中的各章节。连续多章被拦截时程序会主动停止重试，避免无意义等待 |
| 左侧目录为 `dl#dir` 等非标准容器、链接抓不到 | 已增强目录容器识别与全页公共前缀兜底；如需针对特定站点定制，可在 `sites.json` 中按域名扩展规则 |
| 目录出现重复小节、正文段落错乱或夹带水印 | v1.3.0 已对与章节标题同名的正文 h1/h2 自动去重；若站点使用段落乱序、隐藏副本与滚动分段加载，请勾选「浏览器辅助（人机验证）」，程序将滚动加载后按实际可见内容还原顺序并清除水印 |

---

## 六、项目结构

```text
OfflinePageArchiver/
├─ main.py                  # PySide6 图形界面与「说明」对话框
├─ build.py                 # PyInstaller onedir 绿色版构建脚本
├─ requirements.txt         # 依赖清单
├─ template.html            # 离线阅读 HTML 模板（目录/检索/主题/打印）
├─ sites.json               # 站点 XPath 规则配置（可选启用，可按域名扩展）
├─ LICENSE                  # MITNC-1.0 许可证
├─ THIRD_PARTY_NOTICES.md   # 第三方组件许可声明
├─ assets/icon.ico          # 应用图标
├─ samples/demo.html        # 合成的测试样例（不含第三方版权内容）
└─ core/
   ├─ fetcher.py            # URL / 本地 HTML / MHTML 读取、编码嗅探、重试
   ├─ discovery.py          # 目录发现与质量评分（静态/动态共用）
   ├─ renderer.py           # 本机 Chrome/Edge 探测与无头渲染
   ├─ browser_assist.py     # 有头浏览器辅助会话与纯标准库 CDP 客户端
   ├─ crawler.py            # 自动分流与多章节抓取
   ├─ extractor.py          # 正文抽取、噪声过滤、隐藏样式清理、表格回补
   ├─ carousel.py           # 页面 JS 图片轮播元数据解析
   ├─ resources.py          # 图片内联、缩放与 WebP 压缩
   └─ builder.py            # 单页 / 多章节离线 HTML 合成
```

---

## 七、许可与合规

- 作者原创代码采用 **MIT + NO CLAUDE License (MITNC-1.0)** 发布：除协议第 2 条定义的排除方外，任何人均可自由使用、修改、分发与销售，但须保留版权与许可声明并遵守排除条款。该协议属于 **source-available（源码可用）**，不是 OSI 认定的开源许可证，GitHub 会将其标记为「其他 / 自定义许可协议」。
- 本项目依赖的第三方库按各自许可证分发，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 本工具仅用于个人学习保存互联网公开资料。归档他人作品时请尊重原作者著作权，勿公开发布或用于商业用途。
