"""生成应用图标（运行一次即可，产物位于 assets/）。"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
BASE = 1024
PAD = 48
RADIUS = 224
RESAMPLE = Image.Resampling.LANCZOS


def _lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _gradient_square():
    top = (56, 132, 255)
    bottom = (23, 78, 214)
    grad = Image.new("RGB", (BASE, BASE))
    pixels = grad.load()
    for y in range(BASE):
        base = _lerp(top, bottom, y / (BASE - 1))
        for x in range(BASE):
            # 轻微的对角高光，避免大面积纯色显得沉闷
            lift = 10 * (1 - (x + y) / (2 * (BASE - 1)))
            pixels[x, y] = tuple(min(255, round(c + lift)) for c in base)
    return grad


def _rounded_line(draw, p1, p2, width, color):
    draw.line([p1, p2], fill=color, width=width)
    r = width / 2
    for x, y in (p1, p2):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color)


def build_icon():
    # 渐变圆角底板
    mask = Image.new("L", (BASE, BASE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (PAD, PAD, BASE - PAD, BASE - PAD), radius=RADIUS, fill=255
    )
    img = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
    img.paste(_gradient_square(), (0, 0), mask)

    draw = ImageDraw.Draw(img, "RGBA")

    # 顶部柔和高光描边
    draw.rounded_rectangle(
        (PAD + 4, PAD + 4, BASE - PAD - 4, BASE - PAD - 4),
        radius=RADIUS - 4,
        outline=(255, 255, 255, 46),
        width=10,
    )

    # 取景框四角
    left, top, right, bottom = 244, 244, BASE - 244, BASE - 244
    arm = 152
    stroke = 62
    white = (255, 255, 255, 255)
    corners = [
        ((left, top + arm), (left, top), (left + arm, top)),
        ((right - arm, top), (right, top), (right, top + arm)),
        ((left, bottom - arm), (left, bottom), (left + arm, bottom)),
        ((right - arm, bottom), (right, bottom), (right, bottom - arm)),
    ]
    for a, b, c in corners:
        _rounded_line(draw, a, b, stroke, white)
        _rounded_line(draw, b, c, stroke, white)

    # 中心快门圆点
    cx = cy = BASE // 2
    draw.ellipse((cx - 118, cy - 118, cx + 118, cy + 118), fill=white)
    draw.ellipse((cx - 46, cy - 46, cx + 46, cy + 46), fill=(37, 99, 235, 255))

    return img


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = build_icon()
    icon.resize((256, 256), RESAMPLE).save(ASSETS / "app_256.png")
    icon.save(
        ASSETS / "app.ico",
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (40, 40), (32, 32), (24, 24), (20, 20), (16, 16)],
    )
    print("icon generated:", ASSETS / "app.ico")


if __name__ == "__main__":
    main()
