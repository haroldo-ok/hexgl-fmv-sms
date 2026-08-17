/* Capture the REAL HexGL Cityscape track as pre-rendered frames.
 *
 * Loads HexGL's own Three.js r53, its Cityscape track meshes + textures, and its
 * recorded replay (the exact racing line), then reproduces HexGL's CameraChase to
 * render the track from the chase camera at N positions along the lap. The ship
 * mesh is intentionally omitted — we overlay our own SMS sprite. Output: raw RGB
 * frames (frames_rgb.bin) + a few preview PNGs.
 *
 * Run under Xvfb:  xvfb-run -a node capture.js --frames 240 ...
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const createGL = require('gl');
const jpeg = require('jpeg-js');
const { PNG } = require('pngjs');

function arg(name, def) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 ? process.argv[i + 1] : def;
}
const HEXGL = arg('hexgl', path.join(process.env.HOME, 'HexGL'));
const NFRAMES = parseInt(arg('frames', '240'), 10);
const RW = parseInt(arg('rw', '512'), 10);   // render width (downscaled later)
const RH = parseInt(arg('rh', '192'), 10);   // render height
const OUT = arg('out', 'frames_rgb.bin');
const OUTW = parseInt(arg('outw', '256'), 10);
const OUTH = parseInt(arg('outh', '96'), 10);
const PREVIEW = arg('preview', 'preview_real');

// ---- headless GL + a fake canvas so r53's WebGLRenderer is happy ----
const gl = createGL(RW, RH, { preserveDrawingBuffer: true, antialias: false });
if (!gl) { console.error('headless-gl returned null'); process.exit(2); }
const canvas = {
  width: RW, height: RH, style: {},
  addEventListener() {}, removeEventListener() {},
  getContext() { return gl; },
};
// minimal browser globals r53 touches
global.window = { addEventListener() {}, innerWidth: RW, innerHeight: RH };
global.self = global.window;
global.document = {
  createElement(t) {
    if (t === 'canvas') return { width: RW, height: RH, style: {}, getContext() { return gl; }, addEventListener() {} };
    return { style: {} };
  },
  createElementNS() { return { style: {}, getContext() { return gl; } }; },
};
global.navigator = { userAgent: 'node' };

// ---- load HexGL's own three.js r53 into this context ----
const threeSrc = fs.readFileSync(path.join(HEXGL, 'libs/Three.r53.js'), 'utf8');
global.THREE = {};
vm.runInThisContext(threeSrc);
const THREE = global.THREE;
console.log('THREE loaded, REVISION', THREE.REVISION);

// parseMaterials touches ImageUtils.loadTexture -> stub it so geometry parse works
THREE.ImageUtils.loadTexture = function () { return new THREE.Texture(); };

// ---- renderer ----
const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, clearColor: 0x000000 });
renderer.setSize(RW, RH);
renderer.autoClear = true;
renderer.sortObjects = true;

// ---- texture helpers: decode jpg/png -> DataTexture (RGBA) ----
function jpgTexture(file, flipY = true) {
  const raw = jpeg.decode(fs.readFileSync(file), { useTArray: true });
  let data = new Uint8Array(raw.data);            // RGBA
  if (flipY) data = flipRows(data, raw.width, raw.height);
  const tex = new THREE.DataTexture(data, raw.width, raw.height, THREE.RGBAFormat);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.minFilter = THREE.LinearMipMapLinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = true;
  tex.needsUpdate = true;
  return tex;
}
function flipRows(data, w, h) {
  const out = new Uint8Array(data.length), row = w * 4;
  for (let y = 0; y < h; y++) out.set(data.subarray((h - 1 - y) * row, (h - y) * row), y * row);
  return out;
}

// ---- shading mode: cel (default) | flat (--flat) | textured (--tex) ----
const MODE = arg('tex', null) !== null ? 'tex' : (arg('flat', null) !== null ? 'flat' : 'cel');
const OUTLINE = parseFloat(arg('outline', '3.0'));   // world-unit hull outline (0=off)
const BANDS = parseFloat(arg('bands', '3'));
const loader = new THREE.JSONLoader();

function toonMaterial(color) {
  return new THREE.ShaderMaterial({
    uniforms: {
      uColor: { type: 'c', value: new THREE.Color(color) },
      uLightDir: { type: 'v3', value: new THREE.Vector3(0.4, 1.0, 0.35).normalize() },
      uBands: { type: 'f', value: BANDS },
      uAmbient: { type: 'f', value: 0.5 },
    },
    vertexShader:
      'varying vec3 vN;\n' +
      'void main(){ vN = mat3(modelMatrix) * normal;\n' +
      '  gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
    fragmentShader:
      'uniform vec3 uColor; uniform vec3 uLightDir; uniform float uBands; uniform float uAmbient;\n' +
      'varying vec3 vN;\n' +
      'void main(){\n' +
      '  float d = max(dot(normalize(vN), normalize(uLightDir)), 0.0);\n' +
      '  float band = floor(d * uBands) / max(1.0, uBands - 1.0);\n' +
      '  band = clamp(band, 0.0, 1.0);\n' +
      '  float shade = uAmbient + (1.0 - uAmbient) * band;\n' +
      '  gl_FragColor = vec4(uColor * shade, 1.0); }',
    side: THREE.DoubleSide,
  });
}
function outlineMaterial() {
  return new THREE.ShaderMaterial({
    uniforms: { uOutline: { type: 'f', value: OUTLINE } },
    vertexShader:
      'uniform float uOutline;\n' +
      'void main(){ vec3 p = position + normalize(normal) * uOutline;\n' +
      '  gl_Position = projectionMatrix * modelViewMatrix * vec4(p,1.0); }',
    fragmentShader: 'void main(){ gl_FragColor = vec4(0.04,0.04,0.07,1.0); }',
    side: THREE.BackSide,
  });
}

function loadGeo(modelRel) {
  const json = JSON.parse(fs.readFileSync(path.join(HEXGL, modelRel), 'utf8'));
  let geo; loader.createModel(json, function (g) { geo = g; },
    path.dirname(path.join(HEXGL, modelRel)));
  geo.computeBoundingSphere && geo.computeBoundingSphere();
  return geo;
}
function addMesh(scene, modelRel, opts) {
  const geo = loadGeo(modelRel);
  let mat;
  if (MODE === 'cel') mat = toonMaterial(opts.color);
  else if (MODE === 'flat') mat = new THREE.MeshLambertMaterial({ color: opts.color, ambient: opts.color, shading: THREE.FlatShading, side: THREE.DoubleSide });
  else mat = new THREE.MeshBasicMaterial({ map: opts.tex, side: THREE.DoubleSide });
  scene.add(new THREE.Mesh(geo, mat));
  if (MODE === 'cel' && OUTLINE > 0) scene.add(new THREE.Mesh(geo, outlineMaterial()));
}

// ---- scene ----
const scene = new THREE.Scene();
const T = 'textures/tracks/cityscape/';
if (MODE === 'flat') {
  scene.add(new THREE.AmbientLight(0x8088a0));
  const dl = new THREE.DirectionalLight(0xfff2e0, 1.1); dl.position.set(0.4, 1.0, 0.35); scene.add(dl);
}
const NOBUILD = arg('nobuild', null) !== null;   // drop skyscrapers
const partList = MODE === 'tex'
  ? [['track.js', { tex: jpgTexture(path.join(HEXGL, T, 'diffuse.jpg')) }],
     ['scrapers1.js', { tex: jpgTexture(path.join(HEXGL, T, 'scrapers1/diffuse.jpg')) }],
     ['scrapers2.js', { tex: jpgTexture(path.join(HEXGL, T, 'scrapers2/diffuse.jpg')) }],
     ['start.js', { tex: jpgTexture(path.join(HEXGL, T, 'start/diffuse.jpg')) }],
     ['startbanner.js', { tex: jpgTexture(path.join(HEXGL, T, 'start/start.jpg')) }]]
  : [['track.js', { color: 0x5a6a86 }],
     ['scrapers1.js', { color: 0x8fa6c8 }],
     ['scrapers2.js', { color: 0x6076a0 }],
     ['start.js', { color: 0xb0b0b8 }],
     ['startbanner.js', { color: 0xd6602e }]];
const parts = NOBUILD
  ? partList.filter(([f]) => f !== 'scrapers1.js' && f !== 'scrapers2.js')
  : partList;
for (const [f, opts] of parts) {
  try { addMesh(scene, 'geometries/tracks/cityscape/' + f, opts); }
  catch (e) { console.log(f, 'skipped:', e.message); }
}

// ---- sky ----
if (MODE !== 'tex') {
  renderer.setClearColor(new THREE.Color(0xa9bce0), 1);   // solid dusk sky (low churn)
} else {
  const S = 40000, dir = 'textures/skybox/dawnclouds/';
  const files = ['px', 'nx', 'py', 'ny', 'pz', 'nz'];
  const mats = files.map(f => new THREE.MeshBasicMaterial({
    map: jpgTexture(path.join(HEXGL, dir, f + '.jpg'), false), side: THREE.BackSide,
  }));
  scene.add(new THREE.Mesh(new THREE.CubeGeometry(S, S, S, 1, 1, 1), new THREE.MeshFaceMaterial(mats)));
}

const camera = new THREE.PerspectiveCamera(70, RW / RH, 1, 60000);

// ---- camera path from the traced centerline (path.json: world x,y,z loop) ----
const pathData = JSON.parse(fs.readFileSync(arg('path', 'path.json'), 'utf8'));
const P = pathData.path.map(p => new THREE.Vector3(p[0], p[1], p[2]));
const NP = P.length;
const cum = [0];
for (let i = 1; i <= NP; i++) {
  const a = P[i - 1], b = P[i % NP];
  cum.push(cum[i - 1] + a.distanceTo(b));
}
const total = cum[NP];
const SPAN = parseFloat(arg('span', '1'));   // fraction of the loop to cover
const TURNK = parseFloat(arg('turnk', '0')); // curvature weight (0 = uniform arc)
console.log('path points:', NP, 'loop length (world):', total.toFixed(0),
  'span:', SPAN, 'turnk:', TURNK);

// Adaptive frame distribution: accumulate a cost of arc length plus TURNK * the
// heading change, then space frames uniformly in that cost. This packs more
// frames into sharp turns (where the whole scene sweeps) so no single
// position->position delta overflows the ~24-tile VBlank budget and corrupts.
const tang = [];
for (let i = 0; i < NP; i++)
  tang.push(new THREE.Vector3().copy(P[(i + 1) % NP]).subSelf(P[(i - 1 + NP) % NP]).normalize());
const cost = [0];
for (let i = 1; i <= NP; i++) {
  const ds = P[(i - 1) % NP].distanceTo(P[i % NP]);
  const d = Math.max(-1, Math.min(1, tang[(i - 1) % NP].dot(tang[i % NP])));
  cost.push(cost[i - 1] + ds + TURNK * Math.acos(d));
}
const totalCost = cost[NP];
function distForCost(c) {
  c = Math.max(0, Math.min(totalCost, c));
  let lo = 0, hi = NP;
  while (lo < hi) { const m = (lo + hi) >> 1; if (cost[m] < c) lo = m + 1; else hi = m; }
  const i = Math.max(1, lo);
  const seg = Math.max(1e-6, cost[i] - cost[i - 1]);
  const t = (c - cost[i - 1]) / seg;
  return cum[i - 1] + (cum[i] - cum[i - 1]) * t;
}
function frameDistance(f) {
  if (DISTS) return DISTS[Math.min(f, DISTS.length - 1)];
  return TURNK <= 0 ? (f / NFRAMES) * SPAN * total
                    : distForCost((f / NFRAMES) * SPAN * totalCost);
}
// optional explicit per-frame arc-distance schedule (content-aware planning)
const DISTFILE = arg('distfile', null);
const DISTS = DISTFILE
  ? fs.readFileSync(DISTFILE, 'utf8').trim().split(/\s+/).map(Number)
  : null;
if (DISTS) console.log('using distfile:', DISTFILE, DISTS.length, 'distances');

function sampleAt(dist) {
  dist = ((dist % total) + total) % total;
  let lo = 0, hi = NP;
  while (lo < hi) { const m = (lo + hi) >> 1; if (cum[m] < dist) lo = m + 1; else hi = m; }
  const i = Math.max(1, lo);
  const a = P[(i - 1) % NP], b = P[i % NP];
  const seg = Math.max(1e-3, cum[i] - cum[i - 1]);
  const t = (dist - cum[i - 1]) / seg;
  const p = new THREE.Vector3().copy(a).lerpSelf(b, t);
  // forward = central-difference tangent along travel; up = world up
  const nx = P[(i + 1) % NP], pv = P[(i - 2 + NP) % NP];
  const fwd = new THREE.Vector3().copy(nx).subSelf(pv).normalize();
  const up = new THREE.Vector3(0, 1, 0);
  return { p, fwd, up };
}

// ---- HexGL CameraChase, driven by a (pos, forward, up) basis ----
const YOFF = 8.0, ZOFF = 10.0, VIEW = 10.0, SOMAX = 10.0;
const RATIO = parseFloat(arg('ratio', '0.7'));   // steady chase zoom-back
const LOOKUP = parseFloat(arg('lookup', '0'));   // raise look target -> more skyline

function placeCamera(p, fwd, up) {
  const speedOffset = SOMAX * RATIO;
  const target = new THREE.Vector3().copy(p);
  target.subSelf(fwd.clone().multiplyScalar(ZOFF + speedOffset));
  target.addSelf(up.clone().multiplyScalar(YOFF));
  target.y += -up.y * YOFF + YOFF;
  camera.position.copy(target);
  const look = fwd.clone().normalize().multiplyScalar(VIEW).addSelf(p);
  look.y += LOOKUP;
  camera.lookAt(look);
}

// ---- render loop ----
const pix = new Uint8Array(RW * RH * 4);
const outBuf = Buffer.alloc(NFRAMES * OUTW * OUTH * 3);
fs.mkdirSync(PREVIEW, { recursive: true });
// render at a normal aspect, then crop a central vertical band to the wide
// letterbox window -> keeps HexGL's true horizontal FOV (no stretch).
const CROPH = parseInt(arg('croph', String(RH)), 10);
const YBAND = Math.floor((RH - CROPH) / 2);

function downscaleWrite(frameIdx) {
  gl.readPixels(0, 0, RW, RH, gl.RGBA, gl.UNSIGNED_BYTE, pix);
  const sx = RW / OUTW, sy = CROPH / OUTH;
  const base = frameIdx * OUTW * OUTH * 3;
  for (let oy = 0; oy < OUTH; oy++) {
    for (let ox = 0; ox < OUTW; ox++) {
      let r = 0, g = 0, b = 0, n = 0;
      const x0 = Math.floor(ox * sx), x1 = Math.floor((ox + 1) * sx);
      const y0 = YBAND + Math.floor(oy * sy), y1 = YBAND + Math.floor((oy + 1) * sy);
      for (let y = y0; y < y1; y++) {
        const gy = RH - 1 - y;                       // flip (gl origin bottom-left)
        for (let x = x0; x < x1; x++) {
          const o = (gy * RW + x) * 4;
          r += pix[o]; g += pix[o + 1]; b += pix[o + 2]; n++;
        }
      }
      const o = base + (oy * OUTW + ox) * 3;
      outBuf[o] = r / n; outBuf[o + 1] = g / n; outBuf[o + 2] = b / n;
    }
  }
}

function savePreviewFull(name) {
  gl.readPixels(0, 0, RW, RH, gl.RGBA, gl.UNSIGNED_BYTE, pix);
  const png = new PNG({ width: RW, height: RH });
  for (let y = 0; y < RH; y++) {
    const gy = RH - 1 - y;
    for (let x = 0; x < RW; x++) {
      const s = (gy * RW + x) * 4, d = (y * RW + x) * 4;
      png.data[d] = pix[s]; png.data[d + 1] = pix[s + 1];
      png.data[d + 2] = pix[s + 2]; png.data[d + 3] = 255;
    }
  }
  fs.writeFileSync(path.join(PREVIEW, name), PNG.sync.write(png));
}

const single = arg('single', null);
if (single !== null) {
  const d = frameDistance(parseFloat(single));
  const s = sampleAt(d);
  placeCamera(s.p, s.fwd, s.up);
  renderer.render(scene, camera);
  savePreviewFull('single.png');
  console.log('single frame rendered at frac', single);
  process.exit(0);
}

for (let f = 0; f < NFRAMES; f++) {
  const d = frameDistance(f);
  const s = sampleAt(d);
  placeCamera(s.p, s.fwd, s.up);
  renderer.render(scene, camera);
  downscaleWrite(f);
  if (f % Math.max(1, Math.floor(NFRAMES / 6)) === 0) savePreviewFull(`f${String(f).padStart(3, '0')}.png`);
}
fs.writeFileSync(OUT, outBuf);
console.log(`wrote ${OUT}: ${NFRAMES} frames ${OUTW}x${OUTH} RGB; previews in ${PREVIEW}/`);
