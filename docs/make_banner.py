"""Generate the EngineX Player README banner (docs/banner.png)."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 320
ACCENT = (244, 63, 94)  # #f43f5e - the app's accent
BG_TOP = (13, 15, 20)
BG_BOTTOM = (26, 20, 28)

img = Image.new("RGB", (W, H), BG_TOP)
px = img.load()
for y in range(H):
    t = y / (H - 1)
    r = int(BG_TOP[0] * (1 - t) + BG_BOTTOM[0] * t)
    g = int(BG_TOP[1] * (1 - t) + BG_BOTTOM[1] * t)
    b = int(BG_TOP[2] * (1 - t) + BG_BOTTOM[2] * t)
    for x in range(W):
        px[x, y] = (r, g, b)

d = ImageDraw.Draw(img)

# soft accent glow on the right
glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
gd = ImageDraw.Draw(glow)
for i, a in ((260, 26), (200, 40), (140, 58), (90, 78)):
    gd.ellipse(
        (W - 120 - i, H // 2 - i // 2, W - 120 + i, H // 2 + i // 2), fill=ACCENT + (a,)
    )
img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
d = ImageDraw.Draw(img)

fonts = Path("C:/Windows/Fonts")
title_font = ImageFont.truetype(str(fonts / "segoeuib.ttf"), 76)
sub_font = ImageFont.truetype(str(fonts / "segoeui.ttf"), 28)
tag_font = ImageFont.truetype(str(fonts / "segoeui.ttf"), 20)

d.text((72, 92), "EngineX Player", font=title_font, fill=(255, 255, 255))
d.text(
    (76, 186),
    "Музыка · видео · радио · IPTV · 5.1-звук",
    font=sub_font,
    fill=(200, 205, 214),
)
d.text((76, 232), "Windows  ·  PyQt6  ·  mpv  ·  GPL-3.0", font=tag_font, fill=ACCENT)

# accent underline
d.rectangle((76, 172, 76 + 260, 176), fill=ACCENT)

out = Path(__file__).resolve().parent / "banner.png"
img.save(out)
print("saved", out, img.size)
