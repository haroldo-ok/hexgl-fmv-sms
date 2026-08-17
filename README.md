# HexGL — Sega Master System FMV port

A port of [HexGL](https://github.com/BKcore/HexGL) (Bruno Heller / BKcore's WebGL
futuristic racer) to the Sega Master System, as a **full-motion-video** racer.

The road is not a runtime 3D engine — the SMS can't render HexGL's meshes live.
Instead, the **real HexGL Cityscape track** is pre-rendered off-line into a
pre-computed video that the ship's physics *seek* through: hold the accelerator
and the road rushes past; release and it coasts to a stop. The player ship is
drawn on top as hardware sprites. The whole lap is captured from HexGL's own
renderer — cel-shaded (toon ramp + outlines, no textures) — and streamed as a
tile-delta video indexed by simulation position.

This is a **one-track / one-ship test build**, as originally scoped.

![SMS screenshot](hexgl_cel_screenshot.png)

## The ROM

- `hexgl.sms` — **4 MB**, Sega mapper, whole Cityscape lap (1120 frames),
  cel-shaded, ~4% mean reconstruction error.
- **Controls:** **Button 1** = accelerate (**Up** also accelerates),
  **Left / Right** = steer & bank the ship.
- **Emulator:** needs a **4 MB-capable Sega-mapper emulator**
  (e.g. Emulicious, MEmu). Some minimal emulators cap at 1 MB and will show a
  black screen once playback leaves the first megabyte — see *Limitations*.

## How it works

The pipeline turns HexGL's actual track into an SMS-streamable video in five
stages. Only the first three touch HexGL; the last two are the SMS runtime.

1. **Trace the racing line** — `capture/trace_path.py`
   HexGL's shipped replay is degenerate (the ghost never leaves the spawn), so
   the camera path is derived from the same **collision map** HexGL's physics
   use. A ray-casting autopilot follows the drivable corridor
   (`collision.png` red ≥ 250) around the loop, centres itself between the walls,
   and lifts each point to world space —
   `world = (pixel − 1024) / (2048/6000)`, elevation `(r + g·256)/10 + 4` from
   `height.png`. Output: `capture/path.json`, a closed world-space loop.

2. **Render the real track, cel-shaded** — `capture/capture.js`
   Loads HexGL's own **Three.js r53** and its **Cityscape meshes** into a
   headless WebGL context (`headless-gl`). It reproduces HexGL's `CameraChase`
   maths and flies the chase camera along `path.json`, rendering each frame.
   Materials are a custom **toon `ShaderMaterial`** (smooth normals, N·L
   quantised into 2 hard bands + ambient floor) plus **inverted-hull outlines**
   — no textures. Frames are rendered at 16:9 then vertically cropped to a
   letterboxed 256×96 window (avoids fish-eye). Frames are sampled uniformly by
   arc length; optional curvature weighting (`--turnk`) and a content-aware
   schedule (`plan_frames.py`) are available. Output: raw RGB frames.

3. **Quantise to the SMS palette** — `capture/quantize_frames.py`
   Median-cut to ≤16 colours snapped to the SMS 2-bit-per-channel space, with a
   light blur. Output: `frames.bin` (palette indices) + `pal.bin`.

4. **Encode the position-indexed video** — `smsvideo.py`
   Turns the frames into a *seek-don't-play* tile stream: a shared tile
   dictionary plus, per position, the ≤24 tile-cell changes that fit one VBlank,
   with periodic full-frame snapshots for seeking. Output: `gen/video_data.{c,h}`
   + `gen/bank_data.bin`.

5. **Runtime** — `main.c` + `smsvideo.c`
   `main.c` runs the ship sim (throttle → `posf` in 11.5 fixed-point → `pos`;
   steering → `shipx`/`bank`) and draws the ship sprites; `smsvideo.c` streams the
   road to `pos`. Because a busy position can need more tile updates than fit one
   VBlank, the decoder is **resumable and applies each position across up to two
   VBlanks** (≤24 tiles each, ~48 per position): `smsvideo_begin_delta` stages a
   position, `smsvideo_step` uploads a VBlank's worth and reports when done, and
   the video only advances once the current position is fully painted. `seek`
   (snapshot + replay, display OFF) is used on boot and lap-wrap. `mkrom.py` then
   splices the video banks after the 32 KB code ROM, pads to a power of two, and
   fixes the SEGA checksum and size header.

The player ship sprites are pre-rendered separately by `tools/render_ship.py`
(five bank frames, hard-left … hard-right, 60 tiles total).

## Why cel-shaded / why these choices

The SMS can upload only ~24 tiles per VBlank, and a forward chase-cam racer has
the road flowing toward you filling the lower half of the screen — those cells
change every frame. Textured footage therefore blows both the VBlank bandwidth
(reconstruction error ~44%) and the encoder's 16-bit tile dictionary. **Flat /
cel shading is the fix**: solid, banded surfaces stay byte-identical as they
flow, which collapses per-frame churn *and* the unique-tile count, so the whole
lap fits. Framing the camera slightly upward (`--lookup 9`) further shrinks the
fast near-road region. This is the core trick that makes a real-track, whole-lap
FMV feasible on the hardware.

## Building

### Prerequisites

- **SDCC** ≥ 4.2 and **devkitSMS** (`ihx2sms`, `folder2c`, `smstest` on `PATH`)
- **Node.js** ≥ 18 with `gl` (headless-gl), `jpeg-js`, `pngjs`
  (`cd capture && npm install`)
- **Xvfb** + Mesa GL libs (headless-gl needs an X display + libGL)
- **Python 3** with `numpy` and `Pillow`
- A clone of **HexGL** at `~/HexGL` (for the capture stage only)

### Two-stage build

```sh
# Stage 1 — regenerate the video from the real HexGL track (needs HexGL + Xvfb).
# Traces the path (once), renders the cel-shaded lap, quantises to SMS colours:
python3 capture/trace_path.py            # -> capture/path.json (only needed once)
make capture                             # -> frames.bin, pal.bin

# Stage 2 — encode + compile + link + splice into the ROM:
make                                     # -> hexgl.sms
```

`make capture` runs the headless renderer under `xvfb-run`. If you already have
`frames.bin` / `pal.bin`, plain `make` rebuilds the ROM without re-rendering.

### Testing

`make playtest` runs the headless emulator assertions in `tests/playtest.txt`
(boot, button/Up acceleration, coast, steering, lap-wrap).

> **Note:** the stock `smstest` from devkitSMS hard-caps ROM loading at 1 MB
> (`#define MAX_ROM (1024*1024)`), so it silently truncates this 4 MB ROM and the
> video goes black past the first megabyte. To verify the full ROM, rebuild
> `smstest` with `MAX_ROM` raised to `4*1024*1024`. `mkrom.py` already emits the
> correct 2 MB / 4 MB size header for real emulators.

## File layout

```
main.c                 ship sim + sprite drawing + main loop (runtime)
smsvideo.c/.h          position-indexed video player (seek / delta / snapshot)
smsvideo.py            off-line video encoder + verifier
mkrom.py               bank splicer: code + video banks -> .sms, checksum, size
Makefile               capture -> encode -> compile -> link -> splice
pal.bin                16-colour SMS palette for the video

capture/
  trace_path.py        trace the racing line from HexGL's collision/height maps
  capture.js           headless-gl renderer: real r53 meshes, cel-shaded
  quantize_frames.py   RGB frames -> 16-colour SMS indices
  path.json            traced world-space centreline (loop)
  package.json         headless-gl + decoders

tools/
  render_ship.py       pre-render the 5 ship bank-frames (sprite tiles)
  render_track.py      (legacy) the original procedural road — superseded

tests/playtest.txt     headless emulator assertions
gen/                   generated: video_data.{c,h}, bank_data.bin, ship_data.{c,h}
```

## Limitations & notes

- **1-track / 1-ship test build.** One lap, one ship, as scoped.
- **Streaming budget / trailing.** The SMS can repaint only ~24 of 384 tiles per
  VBlank (~6%). When a lot changes at once — a turn, or **buildings leaving the
  frame and their cells reverting to sky** — a single-VBlank budget can't keep up
  and stale tiles trail in the sky. Two things address this: (1) the encoder and
  its verifier model *delta-only* forward play honestly (no free snapshot resets),
  so vacated cells stay high-priority until actually cleared rather than being
  orphaned; and (2) the runtime spends **two VBlanks per position** (≤24 tiles
  each), which doubles the effective budget and roughly halves reconstruction
  error (≈10% → ≈4% mean). A side effect is that heavy positions display for two
  frames, so the video plays a touch slower through very busy sections.
- **Turn spikes.** The single sharpest hairpin still peaks higher for a few frames
  (the full-width horizon shifts a whole tile-row). Frames are sampled uniformly
  by arc length; `capture.js` also supports curvature weighting (`--turnk`) and a
  content-aware schedule (`plan_frames.py` + `--distfile`) if you want to trade
  straights for turns.
- **Look, not textures.** It's a clean cel/vector aesthetic (banded road, dusk
  sky, outlined skyscrapers), not the textured sunset cityscape — that's the
  trade that makes it fit the SMS.
- **4 MB mapper.** Uses the full 8-bit Sega bank register (256 × 16 KB banks).
  Valid on real hardware and 4 MB-aware emulators; 1 MB-only setups can't page
  the upper banks.

## Credits

- **HexGL** © Bruno Heller / BKcore — MIT-licensed. Track meshes, textures,
  collision/height maps and camera maths are from the original project.
- **devkitSMS / SMSlib** (sverx) — SMS toolchain and library.
- Built with the *sega-master-system-devkitsms* skill's `smsvideo` toolkit.
