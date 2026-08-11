from PIL import Image
import os

D = "/app/.screenshots"
for name in ["word_g.png", "word_p.png", "word_y.png", "headline_strip.png"]:
    p = os.path.join(D, name)
    if not os.path.exists(p):
        print("missing", p)
        continue
    im = Image.open(p).convert("L")
    w, h = im.size
    px = im.load()
    # background is dark (<~45). Ink = bright pixels
    rows = []
    for y in range(h):
        cnt = sum(1 for x in range(w) if px[x, y] > 90)
        rows.append(cnt)
    ink_rows = [y for y, c in enumerate(rows) if c > 0]
    print(f"{name}: size={w}x{h} first_ink_row={ink_rows[0] if ink_rows else None} last_ink_row={ink_rows[-1] if ink_rows else None}")
    print("   bottom 12 row ink counts:", rows[-12:])
    # upscale crop for visual check
    im2 = Image.open(p).convert("RGB").resize((w * 3, h * 3), Image.LANCZOS)
    im2.save(os.path.join(D, "zoom_" + name.replace(".png", ".jpg")), quality=70)
