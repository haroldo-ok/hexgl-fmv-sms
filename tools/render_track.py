#!/usr/bin/env python3
"""Render a HexGL-style pseudo-3D racing track as a *seamlessly looping* stream
of pre-rendered frames for the SMS smsvideo FMV pipeline.

Output:
  frames.bin : VN frames, each WIN_H x WIN_W bytes of palette indices 0..15 (row-major)
  pal.bin    : 16 SMS colour bytes (--BBGGRR, 2 bits/channel)
  preview/   : a few upscaled PNGs so a human can eyeball the look

The road is a classic pseudo-3D projection (Jake-Gordon-style curve accumulation)
with a flat surface, glowing cyan edge rails, orange centre chevrons, and canyon
walls, in HexGL's cyan/orange neon palette. Everything that varies along the
track is a periodic function of the segment index with a period dividing VN, so
frame VN connects back to frame 0 with no seam.
"""
import argparse, math, os, struct

W, H = 256, 96                 # video window (pixels)

# ---- SMS palette: (r,g,b) each 0..3. Index order matters (used as tile idx) ----
PAL = [
    (0, 0, 0),   # 0  void / deepest background
    (0, 0, 1),   # 1  sky top (deep navy)
    (0, 1, 2),   # 2  sky mid
    (1, 2, 3),   # 3  sky/horizon glow (pale cyan)
    (0, 1, 1),   # 4  road far (dark teal-grey)
    (1, 1, 2),   # 5  road near (blue-grey)
    (0, 2, 3),   # 6  edge rail dim cyan
    (1, 3, 3),   # 7  edge rail bright cyan
    (3, 1, 0),   # 8  centre chevron orange
    (3, 2, 1),   # 9  chevron bright / hot orange
    (0, 0, 2),   # 10 canyon wall dark
    (0, 2, 2),   # 11 canyon wall lit (cyan tint)
    (3, 3, 3),   # 12 white highlight
    (1, 1, 1),   # 13 neutral grey
    (0, 1, 0),   # 14 dark rail shadow
    (2, 0, 1),   # 15 magenta accent
]

def sms_byte(r, g, b):
    return (r & 3) | ((g & 3) << 2) | ((b & 3) << 4)

# ---- projection / track parameters (all screen-space, calibrated) ----
VN_DEFAULT = 128
SEGL       = 1.0       # world length of one segment == one video position
FOV        = SEGL      # so scale = 1.0 at the nearest boundary (dz = SEGL)
HORIZON    = 20        # window row of the far horizon
PROJ_H     = 78.0      # vertical gain: nearest boundary lands near bottom row
ROAD_HALF  = 150.0     # road half-width in px at scale 1 (nearest)
DRAW       = 60        # segments (boundaries) drawn ahead
CURVE_AMP  = 0.016     # curve strength (px/seg^2, integrated twice over DRAW)

def project(dz):
    """dz = world distance ahead (>0) -> (screen_y, road_half_px, scale)."""
    scale = FOV / dz
    sy = HORIZON + PROJ_H * scale
    half = ROAD_HALF * scale
    return sy, half, scale

def curve_of(seg, vn):
    # periodic over vn -> loops. Two harmonics for a more interesting layout.
    a = math.sin(2.0 * math.pi * seg / vn)
    b = math.sin(2.0 * math.pi * 2.0 * seg / vn + 1.1)
    return CURVE_AMP * (a + 0.45 * b)

def hline(buf, y, x0, x1, col):
    if y < 0 or y >= H:
        return
    if x1 < x0:
        x0, x1 = x1, x0
    x0 = 0 if x0 < 0 else (W - 1 if x0 > W - 1 else x0)
    x1 = 0 if x1 < 0 else (W - 1 if x1 > W - 1 else x1)
    row = buf[y * W:(y + 1) * W]
    for x in range(x0, x1 + 1):
        row[x] = col
    buf[y * W:(y + 1) * W] = row

def render_frame(cam_seg, vn):
    buf = bytearray(W * H)
    # --- sky gradient (above horizon) ---
    for y in range(H):
        if y < HORIZON - 8:
            col = 1
        elif y < HORIZON - 3:
            col = 2
        elif y <= HORIZON:
            col = 3
        else:
            col = 10          # base canyon fill below horizon; road pass overpaints
        buf[y * W:(y + 1) * W] = bytes([col]) * W

    # --- project each segment boundary, accumulating the curve in px ---
    B = []          # per boundary k: (sy, cx, half)
    x = 0.0         # lateral centre offset (px)
    dx = 0.0        # its first difference
    for k in range(DRAW + 1):
        dz = (k + 1) * SEGL
        sy, half, scale = project(dz)
        B.append([sy, W * 0.5 + x, half])
        seg = cam_seg + k
        x += dx
        dx += curve_of(seg, vn)

    # --- fill trapezoids from far to near (nearer overwrites) ---
    for i in range(DRAW - 1, -1, -1):
        syn, cxn, hn = B[i]        # near boundary (lower on screen, bigger)
        syf, cxf, hf = B[i + 1]    # far boundary (higher on screen, smaller)
        y_top = int(round(syf))
        y_bot = int(round(syn))
        if y_bot < 0 or y_top > H - 1:
            continue
        seg = cam_seg + i
        # LOW-CHURN palette choices: everything that a flat interior cell sees is
        # constant, so uniform cells are byte-identical frame-to-frame and cost no
        # delta. Only rails / chevrons / wall boundaries (the moving edges) change.
        chevron = ((seg >> 1) & 3) == 0               # chevron every 8 segs
        denom = (syn - syf) if syn != syf else 1.0
        yy0 = max(0, y_top)
        yy1 = min(H - 1, y_bot)
        for yy in range(yy0, yy1 + 1):
            t = (yy - syf) / denom
            cx = cxf + (cxn - cxf) * t
            half = hf + (hn - hf) * t
            l = int(cx - half); r = int(cx + half)
            rw = int(max(2.0, half * 0.16))
            # canyon walls: shade by *screen row* (depth), not by segment, so the
            # wall interior is a constant per row -> no churn as the track scrolls.
            wallcol = 11 if yy > (HORIZON + H) // 2 else 10
            hline(buf, yy, 0, l - rw - 1, wallcol)
            hline(buf, yy, r + rw + 1, W - 1, wallcol)
            # dim outer glow (constant)
            hline(buf, yy, l - rw * 2, l - rw - 1, 6)
            hline(buf, yy, r + rw + 1, r + rw * 2, 6)
            # road surface: single flat shade
            hline(buf, yy, l, r, 5)
            # bright glowing edge rails (constant colour)
            hline(buf, yy, l - rw, l, 7)
            hline(buf, yy, r, r + rw, 7)
            # centre chevron / lane marker (the moving speed cue)
            if chevron:
                cw = int(max(1.0, half * 0.12))
                hline(buf, yy, int(cx) - cw, int(cx) + cw,
                      9 if t > 0.5 else 8)
    return buf

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--nframes', type=int, default=VN_DEFAULT)
    ap.add_argument('--out', default='frames.bin')
    ap.add_argument('--pal', default='pal.bin')
    ap.add_argument('--preview', default='preview')
    args = ap.parse_args()
    vn = args.nframes

    with open(args.out, 'wb') as f:
        for i in range(vn):
            f.write(bytes(render_frame(i, vn)))
    with open(args.pal, 'wb') as f:
        f.write(bytes(sms_byte(*c) for c in PAL))

    os.makedirs(args.preview, exist_ok=True)
    try:
        from PIL import Image
        rgb = [(int(r * 85), int(g * 85), int(b * 85)) for (r, g, b) in PAL]
        for i in (0, vn // 4, vn // 2, (3 * vn) // 4, vn - 1):
            buf = render_frame(i, vn)
            im = Image.new('RGB', (W, H))
            im.putdata([rgb[buf[j]] for j in range(W * H)])
            im = im.resize((W * 2, H * 2), Image.NEAREST)
            im.save(os.path.join(args.preview, f'track_{i:03d}.png'))
    except Exception as e:
        print('preview skipped:', e)
    print(f'wrote {args.out} ({vn} frames, {W}x{H}), {args.pal}, previews in {args.preview}/')

if __name__ == '__main__':
    main()
