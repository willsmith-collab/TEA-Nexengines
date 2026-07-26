import io, os, sys
import requests
from PIL import Image
from dotenv import dotenv_values

BASE = dotenv_values("/app/frontend/.env").get("REACT_APP_BACKEND_URL").rstrip("/")
print("BASE:", BASE)

def analyze(path):
    url = f"{BASE}{path}"
    r = requests.get(url, timeout=30)
    print(f"\n=== {url} -> {r.status_code}, {len(r.content)} bytes, ct={r.headers.get('content-type')}")
    if r.status_code != 200:
        return
    im = Image.open(io.BytesIO(r.content)).convert("RGBA")
    w, h = im.size
    print(f"size: {w}x{h}")
    px = im.load()
    alpha_pixels = 0
    bbox = im.getbbox()  # based on alpha too
    # compute opaque bbox with alpha > 16
    minx, miny, maxx, maxy = w, h, -1, -1
    gold = 0
    light = 0
    dark = 0
    for y in range(h):
        for x in range(w):
            r_, g_, b_, a_ = px[x, y]
            if a_ > 16:
                alpha_pixels += 1
                minx = min(minx, x); miny = min(miny, y)
                maxx = max(maxx, x); maxy = max(maxy, y)
                if r_ > 180 and 100 < g_ < 200 and b_ < 130:
                    gold += 1
                elif r_ > 180 and g_ > 180 and b_ > 180:
                    light += 1
                elif r_ < 120 and g_ < 120 and b_ < 120:
                    dark += 1
    total = w * h
    print(f"opaque pixels: {alpha_pixels} ({100*alpha_pixels/total:.1f}% of canvas)")
    print(f"transparent: {100*(total-alpha_pixels)/total:.1f}%")
    print(f"opaque bbox: ({minx},{miny})-({maxx},{maxy})  gaps L={minx} T={miny} R={w-1-maxx} B={h-1-maxy}")
    print(f"gold px: {gold} ({100*gold/max(alpha_pixels,1):.1f}%)  light px: {light} ({100*light/max(alpha_pixels,1):.1f}%)  dark px: {dark} ({100*dark/max(alpha_pixels,1):.1f}%)")
    # left/right halves color: NE on left, X on right typically
    midx = (minx + maxx) // 2
    for label, xr in (("LEFT(NE)", range(minx, midx)), ("RIGHT(X)", range(midx, maxx + 1))):
        rs = gs = bs = n = 0
        for y in range(miny, maxy + 1):
            for x in xr:
                r_, g_, b_, a_ = px[x, y]
                if a_ > 128:
                    rs += r_; gs += g_; bs += b_; n += 1
        if n:
            print(f"{label} mean RGB over opaque: ({rs//n},{gs//n},{bs//n}) n={n}")
    # contrast vs #0B0F19
    return im

analyze("/nex-mark.png")
analyze("/nex-logo.png")
