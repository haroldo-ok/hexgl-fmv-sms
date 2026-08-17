#!/usr/bin/env python3
"""Plan a content-aware frame schedule.

Reads a densely, uniformly (by arc length) sampled measurement video and places
the final N frames at equal cumulative on-screen change, so fast-changing
moments (sharp turns AND buildings sweeping past) get more frames and no single
delta overflows the SMS tile budget. A small per-step baseline keeps static
straights from being starved. Writes arc distances (one per final frame).
"""
import argparse
import numpy as np

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--measure', default='measure_q.bin')  # quantized indices
    ap.add_argument('--nmeas', type=int, required=True)
    ap.add_argument('--w', type=int, default=256)
    ap.add_argument('--h', type=int, default=96)
    ap.add_argument('--nframes', type=int, required=True)  # final frame count
    ap.add_argument('--total', type=float, required=True)  # loop arc length
    ap.add_argument('--base', type=float, default=6.0)     # min change/step floor
    ap.add_argument('--out', default='dists.txt')
    a = ap.parse_args()

    d = np.frombuffer(open(a.measure, 'rb').read(), dtype=np.uint8)
    d = d.reshape(a.nmeas, a.h, a.w)
    TW, TH = a.w // 8, a.h // 8                     # 32 x 12 = 384 cells
    # per-cell signature per frame: reshape to (nmeas, TH, 8, TW, 8)
    cells = d.reshape(a.nmeas, TH, 8, TW, 8)
    # changed cells between consecutive frames (any pixel differs in the 8x8)
    change = np.zeros(a.nmeas)
    prev = cells[0]
    for i in range(1, a.nmeas):
        cur = cells[i]
        diff = (cur != prev).any(axis=(1, 3))       # (TH,TW) changed cells
        change[i] = diff.sum()
        prev = cur
    # cost per measurement step: change + baseline (so straights still get frames)
    step = change + a.base
    cost = np.concatenate([[0.0], np.cumsum(step)])  # len nmeas+1... use nmeas
    cost = cost[:a.nmeas]
    total_cost = cost[-1]
    # measurement position i sits at arc distance (i/nmeas)*total
    meas_dist = (np.arange(a.nmeas) / a.nmeas) * a.total
    # place final frames at equal cost, map cost->arc distance
    targets = (np.arange(a.nframes) / a.nframes) * total_cost
    dists = np.interp(targets, cost, meas_dist)
    with open(a.out, 'w') as f:
        f.write('\n'.join(f'{x:.3f}' for x in dists))
    # report concentration
    print(f'planned {a.nframes} frames; change mean {change[1:].mean():.1f} '
          f'max {change[1:].max():.0f} cells/step (of {TW*TH})')
    print(f'wrote {a.out}')

if __name__ == '__main__':
    main()
