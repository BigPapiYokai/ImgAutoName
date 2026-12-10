"""Generate assets/icon.png + assets/icon.ico (run: python make_icon.py).

A photo card with a sparkle: an AI looking at a picture.
"""
import os
from PIL import Image, ImageDraw, ImageFont

S = 512
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
os.makedirs(OUT, exist_ok=True)

def lerp(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
# background rounded square with vertical gradient navy -> purple
bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
bd = ImageDraw.Draw(bg)
top, bot = (30, 58, 138), (124, 58, 237)
for y in range(S):
    bd.line([(0, y), (S, y)], fill=lerp(top, bot, y / S) + (255,))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([6, 6, S - 6, S - 6], radius=96, fill=255)
im.paste(bg, (0, 0), mask)
d = ImageDraw.Draw(im)
# white photo card, slightly rotated look faked with offset shadow card behind
d.rounded_rectangle([118, 150, 420, 388], radius=22, fill=(255, 255, 255, 90))
d.rounded_rectangle([102, 132, 404, 370], radius=22, fill=(255, 255, 255, 255))
# picture inside: sky, sun, mountains
d.rounded_rectangle([126, 156, 380, 346], radius=14, fill=(125, 211, 252, 255))
d.ellipse([300, 176, 352, 228], fill=(251, 191, 36, 255))                      # sun
d.polygon([(126, 346), (210, 240), (282, 346)], fill=(34, 197, 94, 255))       # mountain L
d.polygon([(226, 346), (316, 226), (380, 346)], fill=(22, 163, 74, 255))       # mountain R
d.rounded_rectangle([126, 320, 380, 346], radius=10, fill=(21, 128, 61, 255))   # ground strip
# sparkle star (AI) top-right of the card
cx, cy, r, r2 = 408, 116, 64, 20
star = [(cx, cy - r), (cx + r2, cy - r2), (cx + r, cy), (cx + r2, cy + r2),
        (cx, cy + r), (cx - r2, cy + r2), (cx - r, cy), (cx - r2, cy - r2)]
d.polygon(star, fill=(253, 224, 71, 255))
d.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(255, 255, 255, 255))
# small sparkle
cx2, cy2 = 104, 400
d.polygon([(cx2, cy2 - 30), (cx2 + 9, cy2 - 9), (cx2 + 30, cy2), (cx2 + 9, cy2 + 9),
           (cx2, cy2 + 30), (cx2 - 9, cy2 + 9), (cx2 - 30, cy2), (cx2 - 9, cy2 - 9)],
          fill=(253, 224, 71, 255))
# "AI" lettering bottom-left
try:
    font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 84)
except Exception:
    font = ImageFont.load_default()
d.text((52, 396), "AI", font=font, fill=(255, 255, 255, 255))

im.save(os.path.join(OUT, "icon.png"))
im.save(os.path.join(OUT, "icon.ico"), sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
print("wrote", os.path.join(OUT, "icon.png"), "and icon.ico")
