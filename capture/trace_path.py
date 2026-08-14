#!/usr/bin/env python3
"""Trace the drivable centerline of HexGL's Cityscape track from its collision map
and lift it to world coordinates + elevation, producing a closed camera path.

The shipped replay is degenerate (ship never leaves spawn), so instead we use the
same collision/height maps HexGL's physics use. Corridor = collision.r >= 250.
world<->pixel: pixel = 1024 + world * (2048/6000). height = (r + g*256)/10 + 4.
"""
import json, math, os
import numpy as np
from PIL import Image, ImageDraw

HEXGL = os.path.join(os.environ['HOME'], 'HexGL')
R = 2048.0 / 6000.0
col = np.asarray(Image.open(os.path.join(HEXGL, 'textures/tracks/cityscape/collision.png')).convert('RGB'))
hgt = np.asarray(Image.open(os.path.join(HEXGL, 'textures/tracks/cityscape/height.png')).convert('RGB'))
H, Wd = col.shape[0], col.shape[1]
mask = col[:, :, 0] >= 250          # [row=z, col=x]

def on(x, z):
    xi, zi = int(x), int(z)
    return 0 <= xi < Wd and 0 <= zi < H and mask[zi, xi]

def ray_clear(x, z, dx, dz, maxd=400):
    """distance until leaving the track along (dx,dz)."""
    d = 0.0
    while d < maxd:
        d += 2.0
        if not on(x + dx * d, z + dz * d):
            return d
    return maxd

def world_of(px, pz):
    wx = (px - 1024.0) / R
    wz = (pz - 1024.0) / R
    r, g, b = [int(v) for v in hgt[int(round(pz)) % H, int(round(px)) % Wd]]
    wy = (r + g * 256.0) / 10.0 + 4.0
    return wx, wy, wz

# --- start at spawn, pick initial heading with the most forward clearance ---
sx, sz = 1024 + (-1134 * 2) * R, 1024 + (-443 * 2) * R
best, bh = -1, 0.0
for a in range(0, 360, 5):
    rad = math.radians(a)
    c = ray_clear(sx, sz, math.cos(rad), math.sin(rad))
    if c > best:
        best, bh = c, rad
hx, hz = math.cos(bh), math.sin(bh)
px, pz = sx, sz

path_px = []
STEP = 3.0
MAXTURN = math.radians(7)
traveled = 0.0
closed = False
for it in range(20000):
    # recenter across the corridor (perp raycast)
    perp = (-hz, hx)
    dR = ray_clear(px, pz, perp[0], perp[1], 160)
    dL = ray_clear(px, pz, -perp[0], -perp[1], 160)
    if dR + dL < 300:                       # not in a blown-out area -> center
        shift = (dR - dL) * 0.5
        px += perp[0] * shift
        pz += perp[1] * shift
    # choose heading: best-clearance ray in a forward arc, biased to straight
    bestc, besta = -1, 0.0
    for da in range(-50, 51, 5):
        rad = math.radians(da)
        ddx = hx * math.cos(rad) - hz * math.sin(rad)
        ddz = hx * math.sin(rad) + hz * math.cos(rad)
        c = ray_clear(px, pz, ddx, ddz, 400) - abs(da) * 0.6   # straight bias
        if c > bestc:
            bestc, besta = c, math.radians(da)
    besta = max(-MAXTURN, min(MAXTURN, besta))
    nhx = hx * math.cos(besta) - hz * math.sin(besta)
    nhz = hx * math.sin(besta) + hz * math.cos(besta)
    hx, hz = nhx, nhz
    px += hx * STEP
    pz += hz * STEP
    traveled += STEP
    path_px.append((px, pz))
    if traveled > 800 and math.hypot(px - sx, pz - sz) < 18:
        closed = True
        break

print(f'traced {len(path_px)} pts, arclen~{traveled:.0f}px, closed={closed}')

# --- to world; smooth a little ---
world = [world_of(x, z) for (x, z) in path_px]
# moving-average smooth (wrap)
def smooth(seq, k=5):
    n = len(seq); out = []
    for i in range(n):
        ax = ay = az = 0.0
        for j in range(-k, k + 1):
            wx, wy, wz = seq[(i + j) % n]
            ax += wx; ay += wy; az += wz
        m = 2 * k + 1
        out.append((ax / m, ay / m, az / m))
    return out
world = smooth(world, 6)

json.dump({'R': R, 'path': world, 'closed': closed},
          open('path.json', 'w'))
print('wrote path.json')

# --- overlay preview on the collision mask ---
vis = Image.fromarray((mask * 255).astype('uint8')).convert('RGB')
d = ImageDraw.Draw(vis)
for i in range(len(path_px)):
    x0, z0 = path_px[i]
    x1, z1 = path_px[(i + 1) % len(path_px)]
    d.line([x0, z0, x1, z1], fill=(255, 80, 0), width=4)
d.ellipse([sx - 12, sz - 12, sx + 12, sz + 12], outline=(0, 200, 255), width=4)
vis.resize((768, 768)).save('preview_real/path_overlay.png')
print('wrote preview_real/path_overlay.png')
