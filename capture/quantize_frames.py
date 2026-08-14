#!/usr/bin/env python3
"""Quantize captured RGB frames (frames_rgb.bin) to a shared 16-colour SMS palette.
Emits frames.bin (palette indices 0..15) + pal.bin (16 SMS colour bytes) for the
smsvideo encoder, plus upscaled previews of the final SMS-resolution frames.
"""
import argparse, os
import numpy as np
from PIL import Image

def sms_snap(rgb):                       # snap 0..255 -> nearest of {0,85,170,255}
    return (np.round(rgb / 255.0 * 3) * 85).astype(np.uint8)

def sms_byte(r, g, b):
    return (r // 85) | ((g // 85) << 2) | ((b // 85) << 4)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='inp', default='frames_rgb.bin')
    ap.add_argument('--w', type=int, default=256)
    ap.add_argument('--h', type=int, default=96)
    ap.add_argument('--nframes', type=int, default=240)
    ap.add_argument('--out', default='../frames.bin')
    ap.add_argument('--pal', default='../pal.bin')
    ap.add_argument('--preview', default='preview_real')
    ap.add_argument('--blur', type=float, default=0.0)
    a = ap.parse_args()

    data = np.frombuffer(open(a.inp, 'rb').read(), dtype=np.uint8)
    data = data.reshape(a.nframes, a.h, a.w, 3)
    if a.blur > 0:
        from PIL import ImageFilter
        for f in range(a.nframes):
            im = Image.fromarray(data[f], 'RGB').filter(
                ImageFilter.GaussianBlur(a.blur))
            data = data.copy() if f == 0 else data
            data[f] = np.asarray(im)
    snapped = sms_snap(data.astype(np.float32))

    # Build a shared 16-colour palette via PIL median-cut over a frame subsample,
    # then snap palette entries to the SMS 64-colour space.
    idx = np.linspace(0, a.nframes - 1, min(a.nframes, 48)).astype(int)
    stack = snapped[idx].reshape(-1, a.w, 3)          # (48*h) x w x 3
    pim = Image.fromarray(stack.astype(np.uint8), 'RGB').convert(
        'P', palette=Image.ADAPTIVE, colors=16)
    raw = pim.getpalette()
    n = min(16, len(raw) // 3)
    pal = np.array(raw[:n * 3]).reshape(n, 3)
    pal = sms_snap(pal.astype(np.float32)).astype(np.int32)   # snap to SMS colours
    if n < 16:                                                # pad to 16 entries
        pal = np.vstack([pal, np.zeros((16 - n, 3), np.int32)])

    # map every pixel to nearest palette entry (in SMS RGB space)
    flat = snapped.reshape(-1, 3).astype(np.int32)
    # nearest via squared distance, chunked to bound memory
    out_idx = np.empty(flat.shape[0], dtype=np.uint8)
    CH = 1 << 20
    for s in range(0, flat.shape[0], CH):
        c = flat[s:s + CH]
        d = ((c[:, None, :] - pal[None, :, :]) ** 2).sum(2)
        out_idx[s:s + CH] = d.argmin(1).astype(np.uint8)

    open(a.out, 'wb').write(out_idx.tobytes())
    open(a.pal, 'wb').write(bytes(sms_byte(*pal[i]) for i in range(16)))
    print(f'wrote {a.out} ({a.nframes}x{a.h}x{a.w} indices), {a.pal} (16 SMS colours)')

    # previews of the final SMS-resolution frames
    os.makedirs(a.preview, exist_ok=True)
    palrgb = [tuple(int(v) for v in pal[i]) for i in range(16)]
    oi = out_idx.reshape(a.nframes, a.h, a.w)
    for f in (0, a.nframes // 4, a.nframes // 2, (3 * a.nframes) // 4):
        im = Image.new('RGB', (a.w, a.h))
        im.putdata([palrgb[v] for v in oi[f].reshape(-1)])
        im.resize((a.w * 2, a.h * 2), Image.NEAREST).save(
            os.path.join(a.preview, f'sms_{f:03d}.png'))
    print('previews written')

if __name__ == '__main__':
    main()
