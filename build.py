"""构建 Windows 绿色目录版：python build.py -> dist/OfflinePageArchiver/。

若旧版程序正在运行导致目录被占用，会将新版生成到 dist/OfflinePageArchiver_new_<时间戳>/，
关闭旧版程序后执行 `python build.py --swap` 即可完成替换。
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "OfflinePageArchiver"
DIST = ROOT / "dist"
TARGET = DIST / NAME


def swap_in(new_dir: Path) -> bool:
    """把 new_dir 替换为正式目录；若被占用则保留新版目录并返回 False。"""
    try:
        if TARGET.exists():
            backup = DIST / f"{NAME}_backup_{datetime.now():%Y%m%d_%H%M%S}"
            TARGET.rename(backup)
            print(f"已备份旧版目录：{backup.name}")
        new_dir.rename(TARGET)
        print(f"绿色版已就位：{TARGET}")
        return True
    except PermissionError:
        print(f"旧版程序正在运行，无法替换 {TARGET}。")
        print("关闭旧版程序后执行：python build.py --swap  即可替换。")
        return False


def do_swap():
    candidates = sorted(
        DIST.glob(f"{NAME}_new_*"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        print("未找到待替换的新版目录（dist/OfflinePageArchiver_new_*）。")
        return
    swap_in(candidates[0])


def main():
    if "--swap" in sys.argv:
        do_swap()
        return

    icon = ROOT / "assets" / "icon.ico"
    if not icon.exists():
        subprocess.check_call([sys.executable, str(ROOT / "assets" / "make_icon.py")], cwd=str(ROOT))
    sep = os.pathsep
    staging = DIST / "_staging"
    staged = staging / NAME
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", NAME,
        "--distpath", str(staging),
        "--add-data", f"{ROOT / 'template.html'}{sep}.",
        "--add-data", f"{ROOT / 'sites.json'}{sep}.",
        "--add-data", f"{ROOT / 'assets' / 'icon.ico'}{sep}assets",
        "--collect-data", "trafilatura",
        "--collect-data", "charset_normalizer",
        "--hidden-import", "lxml.etree",
        "--hidden-import", "lxml.html",
        "--hidden-import", "readability",
        "--hidden-import", "PIL._webp",
    ]
    cmd += ["--icon", str(icon)]
    cmd.append(str(ROOT / "main.py"))

    print("执行打包：", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))

    if swap_in(staged):
        final_dir = TARGET
    else:
        alt = DIST / f"{NAME}_new_{datetime.now():%Y%m%d_%H%M%S}"
        staged.rename(alt)
        final_dir = alt
    # 随绿色版附带本项目许可与第三方许可声明
    for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md"):
        src = ROOT / notice
        if src.exists():
            (final_dir / notice).write_bytes(src.read_bytes())
    print("可直接整个目录拷贝使用；配置文件 config.json 会在首次运行时生成于程序目录。")


if __name__ == "__main__":
    main()
