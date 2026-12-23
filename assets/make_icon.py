"""生成应用图标 assets/icon.ico（仅依赖 Pillow，构建时若图标缺失会自动调用）。"""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "icon.ico"


def main():
    size = 256
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, 248, 248), radius=42, fill=(164, 55, 40, 255))
    d.rounded_rectangle((26, 26, 230, 230), radius=28, outline=(201, 163, 92, 255), width=4)
    font = None
    for p in [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]:
        if Path(p).exists():
            font = ImageFont.truetype(p, 126)
            break
    if font:
        bb = d.textbbox((0, 0), "档", font=font)
        d.text(
            ((size - (bb[2] - bb[0])) / 2 - bb[0], (size - (bb[3] - bb[1])) / 2 - bb[1] - 4),
            "档", font=font, fill=(255, 253, 248, 255),
        )
    else:
        d.rectangle((70, 60, 186, 196), outline=(255, 255, 255, 255), width=10)
    im.save(OUT, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon:", OUT)


if __name__ == "__main__":
    main()
