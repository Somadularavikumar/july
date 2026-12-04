/* ============ 🔬 X-RAY SCAN: hold an object up, July turns it into a hologram you can take apart ============
   Say "July, scan this" / "what is this" (or open the dashboard with ?scan=1).
   1. Camera photo -> Gemini identifies the object and where it is in the photo (server: july/tools/xray.py).
   2. The object becomes a hologram: the real photo cut out and layered in 3D, inside a wireframe shell.
   3. Gemini lists what's inside (quick list in ~6 s, a detailed teardown upgrades it ~20 s later).
   Hands (MediaPipe hand landmarker, 2 hands, runs in the browser):
   - LEFT hand: open your fingers = the hologram explodes into its parts; close = it reassembles. Move = rotate.
   - RIGHT hand: pinch a part = grab it; let go = it stays aside with a short card.
     Pinch a set-aside part and HOLD (ring fills), then open your hand = it expands into the full info hologram.
     Quick pinch on a set-aside part = put it back. Fist = close the big card.
   Mouse works too: drag a part, double-click it to expand, scroll to explode, drag empty space to rotate.
   Uses globals from index.html: api, grabFrame, ensureCamera, cameraQuality, motion, speak, addMsg, esc, hint,
   oneEuro, d3, MP, voiceOn, dbg. */

const THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js";
const HAND_MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";
const KIND_COLOR = { chip: 0x5ab8ff, board: 0x3dffa8, battery: 0x9dff5a, speaker: 0xff5fd2, microphone: 0xff8fe0, camera: 0xffd34d,
  lens: 0xffd34d, screen: 0x7ad7ff, motor: 0xffad40, sensor: 0xb48cff, antenna: 0x5affff, coil: 0xffad40, connector: 0xc0c8d8,
  button: 0xc0c8d8, magnet: 0xff6b6b, shell: 0x5affff, frame: 0x8fa3c0, cable: 0xffad40, other: 0x9fe8ff };
const SIZE = 2.6;                       // the object's biggest side, in scene units

let THREE = null, handsModel = null, libsPromise = null;
const wait = ms => new Promise(r => setTimeout(r, ms));
const XR = { open: false, el: null, scanId: 0, obj: null, parts: [], pending: null, deep: false,
  explode: 0, explodeT: 0, yaw: 0, yawT: 0, pitch: -.12, auto: true, flip: localStorage.getItem("july.xr.flip") === "1",
  cur: { x: innerWidth * .7, y: innerHeight * .5, on: false, src: "", seen: 0 }, pinch: false, pc: 0, po: 0, grab: null,
  hover: null, expanded: null, fist: 0, left: null, lastVT: -1, t0: performance.now(), raf: 0 };

/* ---------------- look ---------------- */
const CSS = `
#xray{position:fixed;inset:0;z-index:300;display:none;color:#cfefff;overflow:hidden;user-select:none;
  background:radial-gradient(ellipse at 50% 45%,rgba(6,26,40,.94),rgba(1,5,9,.985) 70%)}
#xray.on{display:block;animation:xrIn .45s ease-out}
@keyframes xrIn{from{opacity:0;transform:scale(1.03)}to{opacity:1;transform:none}}
#xray .xgrid{position:absolute;inset:0;pointer-events:none;background-size:44px 44px;
  background-image:linear-gradient(rgba(0,229,255,.05) 1px,transparent 1px),linear-gradient(90deg,rgba(0,229,255,.05) 1px,transparent 1px);
  -webkit-mask-image:radial-gradient(ellipse at center,#000 25%,transparent 72%);mask-image:radial-gradient(ellipse at center,#000 25%,transparent 72%)}
#xray canvas.gl{position:absolute;inset:0;width:100%;height:100%}
#xray canvas.gl.soft{filter:drop-shadow(0 0 6px rgba(0,229,255,.35))}
#xrLines{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
#xrLines path.l{fill:none;stroke:rgba(120,235,255,.55);stroke-width:1}
#xrLines path.d{fill:rgba(160,245,255,.9)}
#xrLines path.h{fill:none;stroke:#ffc35a;stroke-width:1.4}
#xrHead{position:absolute;left:34px;top:26px;max-width:46vw;pointer-events:none}
#xrHead .k{font:600 11px var(--hud);letter-spacing:.32em;color:var(--c)}
#xrName{font:800 30px var(--hud);letter-spacing:.04em;color:#fff;text-shadow:0 0 22px rgba(0,229,255,.65);margin:6px 0 4px;line-height:1.1}
#xrSub{font-size:14px;color:#9fc7d8;line-height:1.45}
#xrBadges{margin-top:10px;display:flex;gap:8px;flex-wrap:wrap}
#xrBadges span{font:600 10px var(--hud);letter-spacing:.18em;padding:4px 9px;border:1px solid rgba(0,229,255,.4);color:var(--c);background:rgba(0,229,255,.06)}
#xrBadges span.w{border-color:rgba(255,181,71,.55);color:var(--warn);background:rgba(255,181,71,.07)}
#xrBadges span.g{border-color:rgba(61,255,168,.55);color:var(--ok);background:rgba(61,255,168,.07)}
#xrStatus{position:absolute;left:50%;bottom:92px;transform:translateX(-50%);font:600 13px var(--hud);letter-spacing:.28em;color:var(--c);text-shadow:0 0 3px #000,0 0 8px #000,0 0 14px rgba(0,0,0,.9);
  text-shadow:0 0 12px rgba(0,229,255,.6);white-space:nowrap;pointer-events:none}
#xrStatus.busy::after{content:"";display:inline-block;width:10px;height:10px;margin-left:12px;border:2px solid var(--c);border-right-color:transparent;border-radius:50%;animation:xrSpin .7s linear infinite;vertical-align:-1px}
@keyframes xrSpin{to{transform:rotate(360deg)}}
#xrHelp{position:absolute;left:50%;bottom:26px;transform:translateX(-50%);display:flex;gap:28px;font-size:12.5px;color:#8fb6c8;white-space:nowrap;pointer-events:none}
#xrHelp b{font:700 10px var(--hud);letter-spacing:.2em;margin-right:8px}
#xrHelp .l b{color:var(--warn)} #xrHelp .r b{color:var(--ok)}
#xrClose{position:absolute;right:26px;top:22px;width:40px;height:40px;border:1px solid rgba(0,229,255,.4);background:rgba(0,229,255,.06);color:var(--c);font-size:20px;cursor:pointer}
#xrClose:hover{background:rgba(0,229,255,.18)}
#xrCam{position:absolute;left:26px;bottom:26px;width:232px;height:174px;border:1px solid rgba(0,229,255,.35);overflow:hidden;background:#000}
#xrCam video,#xrCam canvas{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transform:scaleX(-1)}
#xrCam video{opacity:.55;filter:saturate(.3) brightness(1.1)}
#xrCam i{position:absolute;left:8px;top:6px;font:600 9px var(--hud);letter-spacing:.2em;color:var(--c);font-style:normal}
#xrStage{position:absolute;left:50%;top:47%;transform:translate(-50%,-50%);width:min(62vw,820px);aspect-ratio:16/9;display:none;border:1px solid rgba(0,229,255,.5);overflow:hidden;background:#000}
#xrStage.on{display:block}
#xrStage video,#xrStage img{width:100%;height:100%;object-fit:cover;display:block}
#xrStage video{transform:scaleX(-1)}
#xrStage .ret{position:absolute;inset:14%;border:2px solid rgba(0,229,255,.0);pointer-events:none;
  background:linear-gradient(var(--c),var(--c)) 0 0/34px 2px,linear-gradient(var(--c),var(--c)) 0 0/2px 34px,
  linear-gradient(var(--c),var(--c)) 100% 0/34px 2px,linear-gradient(var(--c),var(--c)) 100% 0/2px 34px,
  linear-gradient(var(--c),var(--c)) 0 100%/34px 2px,linear-gradient(var(--c),var(--c)) 0 100%/2px 34px,
  linear-gradient(var(--c),var(--c)) 100% 100%/34px 2px,linear-gradient(var(--c),var(--c)) 100% 100%/2px 34px;background-repeat:no-repeat}
#xrStage .beam{position:absolute;left:0;right:0;height:3px;background:var(--c);box-shadow:0 0 22px 6px rgba(0,229,255,.55);display:none;animation:xrBeam 1.3s ease-in-out infinite alternate}
#xrStage.scanning .beam{display:block} #xrStage.scanning img{filter:saturate(.4) brightness(.8) contrast(1.15)}
@keyframes xrBeam{from{top:0}to{top:calc(100% - 3px)}}
#xrStage .box{position:absolute;border:2px solid var(--ok);box-shadow:0 0 18px rgba(61,255,168,.6);display:none}
#xrCount{position:absolute;left:50%;top:47%;transform:translate(-50%,-50%);font:800 120px var(--hud);color:#fff;text-shadow:0 0 40px var(--c);pointer-events:none;display:none}
.xrLabel{position:absolute;transform:translate(-50%,-100%);font:600 10.5px var(--hud);letter-spacing:.12em;padding:3px 7px;white-space:nowrap;pointer-events:none;
  color:#e6fbff;background:rgba(0,20,30,.55);border-left:2px solid var(--c);transition:opacity .2s}
.xrLabel.hi{font-size:12px;background:rgba(0,229,255,.18)}
.xrCard{position:absolute;width:240px;transform:translate(24px,-50%);padding:10px 12px;font-size:12.5px;line-height:1.4;pointer-events:none;
  background:linear-gradient(135deg,rgba(0,40,55,.82),rgba(0,18,28,.82));border:1px solid rgba(0,229,255,.45);box-shadow:0 0 24px rgba(0,229,255,.18);
  clip-path:polygon(0 0,calc(100% - 12px) 0,100% 12px,100% 100%,12px 100%,0 calc(100% - 12px));animation:xrPop .25s ease-out}
.xrCard h4{font:700 12px var(--hud);letter-spacing:.1em;color:#fff;margin:0 0 2px}
.xrCard .m{font:600 10px var(--hud);letter-spacing:.14em;color:var(--c);margin-bottom:5px}
.xrCard .t{color:#a9cbd9}
.xrCard .tip{margin-top:6px;font:600 9px var(--hud);letter-spacing:.16em;color:var(--ok)}
@keyframes xrPop{from{opacity:0;transform:translate(10px,-50%) scale(.92)}to{opacity:1}}
#xrPanel{position:absolute;right:4vw;top:50%;width:min(480px,42vw);max-height:78vh;overflow:auto;transform:translateY(-50%);display:none;padding:22px 24px;
  background:linear-gradient(160deg,rgba(0,45,62,.86),rgba(0,14,22,.9));border:1px solid rgba(0,229,255,.55);box-shadow:0 0 50px rgba(0,229,255,.22),inset 0 0 40px rgba(0,229,255,.06);
  clip-path:polygon(0 0,calc(100% - 22px) 0,100% 22px,100% 100%,22px 100%,0 calc(100% - 22px))}
#xrPanel.on{display:block;animation:xrPanel .4s cubic-bezier(.2,.9,.3,1.2)}
@keyframes xrPanel{from{opacity:0;transform:translateY(-50%) scale(.6);filter:blur(6px)}to{opacity:1;transform:translateY(-50%)}}
#xrPanel::before{content:"";position:absolute;inset:0;pointer-events:none;background:repeating-linear-gradient(0deg,rgba(0,229,255,.05) 0 1px,transparent 1px 3px)}
#xrPanel .k{font:600 10px var(--hud);letter-spacing:.3em;color:var(--c)}
#xrPanel h2{font:800 24px var(--hud);color:#fff;margin:6px 0 2px;text-shadow:0 0 18px rgba(0,229,255,.5)}
#xrPanel .sub{font:600 11px var(--hud);letter-spacing:.12em;color:var(--c2);margin-bottom:12px}
#xrPanel p{margin:0 0 10px;font-size:14px;line-height:1.55;color:#cde9f3}
#xrPanel p b{font:700 10px var(--hud);letter-spacing:.2em;color:var(--c);display:block;margin-bottom:2px}
#xrPanel table{width:100%;border-collapse:collapse;margin:4px 0 12px;font-size:13px}
#xrPanel td{padding:6px 8px;border-bottom:1px solid rgba(0,229,255,.14)}
#xrPanel td:first-child{color:#86aebf;width:42%}
#xrPanel td:last-child{color:#fff}
#xrPanel .fact{border-left:3px solid var(--ok);padding:8px 12px;background:rgba(61,255,168,.06)}
#xrPanel .est{display:inline-block;font:600 9px var(--hud);letter-spacing:.18em;color:var(--warn);border:1px solid rgba(255,181,71,.5);padding:3px 7px;margin-left:8px;vertical-align:3px}
#xrPanel .x{position:absolute;right:16px;top:14px;font:600 10px var(--hud);letter-spacing:.16em;color:#7fa8b9;cursor:pointer}
#xrCursor{position:absolute;left:0;top:0;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%;pointer-events:none;display:none;
  border:2px solid var(--ok);box-shadow:0 0 14px rgba(61,255,168,.6);transition:width .12s,height .12s,margin .12s,background .12s}
#xrCursor.on{display:block}
#xrCursor.hov{width:46px;height:46px;margin:-23px 0 0 -23px}
#xrCursor.pin{background:rgba(61,255,168,.35);width:24px;height:24px;margin:-12px 0 0 -12px}
#xrCursor .arm{position:absolute;inset:-7px;border-radius:50%;background:conic-gradient(var(--ok) var(--p,0%),transparent 0);
  -webkit-mask:radial-gradient(circle,transparent 58%,#000 60%);mask:radial-gradient(circle,transparent 58%,#000 60%)}
#xrRetry{position:absolute;left:50%;bottom:130px;transform:translateX(-50%);display:none;font:700 12px var(--hud);letter-spacing:.2em;padding:10px 20px;
  color:var(--c);background:rgba(0,229,255,.08);border:1px solid rgba(0,229,255,.5);cursor:pointer}
`;

function buildDom(){
  if (XR.el) return;
  const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
  const el = document.createElement("div"); el.id = "xray";
  el.innerHTML = `<div class="xgrid"></div><canvas class="gl"></canvas><svg id="xrLines"><path class="l"/><path class="h"/><path class="d"/></svg><div id="xrLabels"></div>
    <div id="xrHead"><div class="k">X-RAY SCAN</div><div id="xrName">—</div><div id="xrSub"></div><div id="xrBadges"></div></div>
    <div id="xrStage"><video muted playsinline></video><img alt=""><div class="ret"></div><div class="box"></div><div class="beam"></div></div>
    <div id="xrCount"></div><div id="xrStatus"></div><button id="xrRetry" type="button">SCAN AGAIN</button>
    <div id="xrHelp"><span class="l"><b>LEFT HAND</b>open to see inside · move to turn</span>
      <span class="r"><b>RIGHT HAND</b>pinch a part to grab · hold &amp; open to expand</span></div>
    <div id="xrCam"><video muted playsinline></video><canvas width="320" height="240"></canvas><i>HANDS</i></div>
    <div id="xrPanel"></div><div id="xrCursor"><div class="arm"></div></div>
    <button id="xrClose" type="button" title="Close (Esc)">✕</button>`;
  document.body.appendChild(el); XR.el = el;
  [XR.svgL, XR.svgH, XR.svgD] = ["l", "h", "d"].map(c => el.querySelector(`#xrLines path.${c}`));
  el.querySelector("#xrClose").onclick = close;
  el.querySelector("#xrRetry").onclick = () => scan();
  const cv = el.querySelector("canvas.gl");
  cv.addEventListener("pointermove", e => { if (performance.now() - XR.cur.seen > 600 || XR.cur.src === "mouse") mouseCursor(e); });
  cv.addEventListener("pointerdown", e => { mouseCursor(e); XR.mouseDrag = { x: e.clientX, yaw: XR.yawT, moved: false }; pinchDown(); });
  addEventListener("pointerup", () => { if (!XR.open || !XR.mouseDrag) return; XR.mouseDrag = null; pinchUp(); });
  cv.addEventListener("dblclick", () => { const p = pick(); if (p && p.mode === "docked") expand(p); });
  cv.addEventListener("wheel", e => { XR.explodeT = clamp(XR.explodeT - e.deltaY * .0015); XR.voiceExplode = XR.explodeT; }, { passive: true });
  addEventListener("keydown", e => { if (XR.open && e.key === "Escape"){ (XR.expanded || XR.diag) ? closePanel() : close(); } });
  addEventListener("resize", resize);
}
const $x = s => XR.el.querySelector(s);
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
function status(t, busy){ const s = $x("#xrStatus"); s.textContent = t || ""; s.classList.toggle("busy", !!busy); }
function badges(list){ $x("#xrBadges").innerHTML = list.map(([t, c]) => `<span class="${c || ""}">${esc(t)}</span>`).join(""); }
function say(line){ addMsg("j", esc(line)); if (voiceOn) speak(line); }

/* ---------------- libraries (loaded the first time) ---------------- */
function loadLibs(){
  if (libsPromise) return libsPromise;
  // The 3D engine is what the hologram needs; hand tracking loads alongside it and, if that download
  // hiccups, the hologram still works (mouse + voice) and hand tracking is retried in the background.
  loadHands();
  libsPromise = (async () => {
    for (let i = 0; ; i++){
      try { THREE = await import("three"); break; }               // same copy the bloom add-ons use (import map)
      catch (e){ try { THREE = await import(THREE_URL); break; } catch (e2){ if (i >= 2) throw e2; await wait(800); } }
    }
    let fx = null;                                                 // glow pass: optional, the hologram works without it
    try {
      const A = "three/addons/postprocessing/";
      const [c, r, b, o] = await Promise.all([import(A + "EffectComposer.js"), import(A + "RenderPass.js"), import(A + "UnrealBloomPass.js"), import(A + "OutputPass.js")]);
      fx = { EffectComposer: c.EffectComposer, RenderPass: r.RenderPass, UnrealBloomPass: b.UnrealBloomPass, OutputPass: o.OutputPass };
    } catch (e){ dbg("xray bloom: " + e.message); }
    initGL(fx);
  })();
  libsPromise.catch(e => { libsPromise = null; dbg("xray libs: " + e.message); });
  return libsPromise;
}
let handsPromise = null;
function loadHands(){
  if (handsModel || handsPromise) return handsPromise;
  handsPromise = (async () => {
    for (let i = 0; i < 3 && !handsModel; i++){
      try {
        const vis = await import(MP + "/vision_bundle.mjs");
        const fs = await vis.FilesetResolver.forVisionTasks(MP + "/wasm");
        const opts = d => ({ baseOptions: { modelAssetPath: HAND_MODEL, delegate: d }, runningMode: "VIDEO", numHands: 2,
          minHandDetectionConfidence: .55, minHandPresenceConfidence: .55, minTrackingConfidence: .5 });
        try { handsModel = await vis.HandLandmarker.createFromOptions(fs, opts("GPU")); }
        catch (e){ handsModel = await vis.HandLandmarker.createFromOptions(fs, opts("CPU")); }
      } catch (e){ dbg("xray hands: " + e.message); await wait(1500); }
    }
  })().finally(() => { handsPromise = null; });
  return handsPromise;
}

/* ---------------- 3D scene ---------------- */
let renderer, scene, camera, root, shellGroup, partsGroup, raycaster, AMBER, FAULT;
const SAFE = `vec3 safeN(vec3 v){ float l = length(v); return l > 1e-6 ? v / l : vec3(0., 0., 1.); }
  vec4 finite(vec4 c){ return (any(isnan(c)) || any(isinf(c))) ? vec4(0.) : min(c, vec4(8.)); }
  `;
const HOLO_V = `varying vec3 vN; varying vec3 vV;
  vec3 safeN(vec3 v){ float l = length(v); return l > 1e-6 ? v / l : vec3(0., 0., 1.); }
  void main(){ vec4 mv = modelViewMatrix * vec4(position, 1.); vN = safeN(normalMatrix * normal); vV = safeN(-mv.xyz); gl_Position = projectionMatrix * mv; }`;
const HOLO_F = `uniform vec3 color; uniform float opacity; uniform float time; uniform float hi; varying vec3 vN; varying vec3 vV;
  ` + SAFE + `
  void main(){ float f = pow(clamp(1. - abs(dot(safeN(vN), safeN(vV))), 0., 1.), 2.2);
    float scan = .82 + .18 * sin(gl_FragCoord.y * .9 - time * 7.);
    float a = (.07 + f * .85 + hi * .28) * opacity * scan;
    vec3 c = mix(color, vec3(1., .74, .3), hi * .85);
    gl_FragColor = finite(vec4(c * (1. + hi * .5) + f * .25, clamp(a, 0., 1.))); }`;
const PHOTO_V = `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`;
const PHOTO_F = `uniform sampler2D map; uniform float opacity; uniform float time; uniform float build; uniform float depth; varying vec2 vUv;
  ` + SAFE + `
  void main(){
    if (vUv.y > build + .002) discard;
    vec4 t = texture2D(map, vUv); float l = dot(t.rgb, vec3(.3, .59, .11));
    vec2 d = abs(vUv - .5) * 2.; float edge = 1. - smoothstep(.78, 1., max(d.x, d.y));
    float scan = .78 + .22 * sin(vUv.y * 380. - time * 8.);
    float flick = .93 + .07 * sin(time * 37.) * sin(time * 13.);
    vec3 c = mix(vec3(.02, .3, .55), vec3(.45, .88, 1.), l); c = mix(c, t.rgb, .22);
    float line = (1. - smoothstep(0., .012, abs(vUv.y - build))) * step(build, .999);
    float a = (.14 + l * .42) * edge * scan * flick * opacity * (1. - depth * .6) + line * edge;
    gl_FragColor = finite(vec4(c + line * vec3(.4, 1., 1.), clamp(a, 0., 1.))); }`;

const BEAM_F = `uniform float time; uniform float opacity; varying vec2 vUv;
  ` + SAFE + `
  void main(){ float up = clamp(vUv.y, 0., 1.); float fade = pow(1. - up, 1.6);
    float rays = .55 + .45 * sin(vUv.x * 6.2831 * 24. + time * .8) * sin(vUv.x * 6.2831 * 7. - time * .5);
    float scan = .7 + .3 * sin(up * 60. - time * 5.);
    gl_FragColor = finite(vec4(vec3(.15, .75, 1.), clamp(fade * rays * scan * .16 * opacity, 0., 1.))); }`;

/* HUD rings: tick-mark circles and arc segments that slowly turn around the hologram */
function ticksRing(r, n, len, color, opacity){
  const v = [];
  for (let i = 0; i < n; i++){
    const a = i / n * Math.PI * 2, l = i % 6 === 0 ? len * 2.2 : len, c = Math.cos(a), s = Math.sin(a);
    v.push(c * r, 0, s * r, c * (r + l), 0, s * (r + l));
  }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(v, 3));
  return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false }));
}
function arcRing(r, arcs, color, opacity){
  const v = [];
  arcs.forEach(([a0, a1]) => { const n = 48; for (let i = 0; i < n; i++){
    const t0 = a0 + (a1 - a0) * i / n, t1 = a0 + (a1 - a0) * (i + 1) / n;
    v.push(Math.cos(t0) * r, 0, Math.sin(t0) * r, Math.cos(t1) * r, 0, Math.sin(t1) * r); } });
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(v, 3));
  return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false }));
}

function initGL(fx){
  if (renderer) return;
  const cv = $x("canvas.gl");
  renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: true, alpha: true, premultipliedAlpha: true });
  renderer.setPixelRatio(Math.min(1.5, devicePixelRatio)); renderer.setClearColor(0x000000, 0);
  scene = new THREE.Scene(); AMBER = new THREE.Color(0xffc35a); FAULT = new THREE.Color(0xff5a5a);
  camera = new THREE.PerspectiveCamera(40, 1, .1, 100); camera.position.set(0, .2, 7.2); camera.lookAt(0, 0, 0);
  root = new THREE.Group(); scene.add(root);
  shellGroup = new THREE.Group(); partsGroup = new THREE.Group(); root.add(shellGroup, partsGroup);
  raycaster = new THREE.Raycaster();
  // projector base: glowing floor rings + a soft light beam rising into the hologram
  const ring = new THREE.Mesh(new THREE.RingGeometry(2.1, 2.14, 96), new THREE.MeshBasicMaterial({ color: 0x00e5ff, transparent: true, opacity: .35, side: THREE.DoubleSide, blending: THREE.AdditiveBlending, depthWrite: false }));
  ring.rotation.x = -Math.PI / 2; ring.position.y = -2.05; scene.add(ring); XR.ring = ring;
  const ring2 = ring.clone(); ring2.scale.setScalar(.72); ring2.material = ring.material.clone(); ring2.material.opacity = .18; scene.add(ring2); XR.ring2 = ring2;
  const disc = new THREE.Mesh(new THREE.CircleGeometry(.55, 48), new THREE.MeshBasicMaterial({ color: 0x38d8ff, transparent: true, opacity: .5, blending: THREE.AdditiveBlending, depthWrite: false }));
  disc.rotation.x = -Math.PI / 2; disc.position.y = -2.04; scene.add(disc);
  const beam = new THREE.Mesh(new THREE.CylinderGeometry(2.0, .5, 3.9, 64, 1, true),
    new THREE.ShaderMaterial({ vertexShader: PHOTO_V, fragmentShader: BEAM_F, transparent: true, depthWrite: false, side: THREE.DoubleSide,
      blending: THREE.AdditiveBlending, uniforms: { time: { value: 0 }, opacity: { value: 1 } } }));
  beam.position.y = -2.05 + 3.9 / 2; scene.add(beam); XR.beam = beam;
  // HUD rings around the object
  const hud = new THREE.Group(); scene.add(hud); XR.hud = hud;
  const h1 = ticksRing(2.35, 120, .06, 0x4fdcff, .5); h1.position.y = -1.7;
  const h2 = arcRing(2.6, [[0, 1.1], [1.6, 2.2], [2.9, 4.6], [5.0, 5.7]], 0x00e5ff, .6); h2.position.y = -1.7;
  const h3 = arcRing(2.05, [[.3, 1.9], [3.4, 5.2]], 0x8ff0ff, .35); h3.rotation.x = Math.PI / 2 - .35;
  const h4 = ticksRing(1.95, 72, .05, 0xffc35a, .28); h4.rotation.x = Math.PI / 2 - .35;
  hud.add(h1, h2, h3, h4); XR.hudRings = [h1, h2, h3, h4];
  const pts = new Float32Array(600 * 3);
  for (let i = 0; i < 600; i++){ const r = 3 + Math.random() * 5, a = Math.random() * Math.PI * 2; pts.set([Math.cos(a) * r, (Math.random() - .5) * 6, Math.sin(a) * r - 2], i * 3); }
  const pg = new THREE.BufferGeometry(); pg.setAttribute("position", new THREE.BufferAttribute(pts, 3));
  XR.dust = new THREE.Points(pg, new THREE.PointsMaterial({ color: 0x5ad8ff, size: .025, transparent: true, opacity: .5, blending: THREE.AdditiveBlending, depthWrite: false })); scene.add(XR.dust);
  // glow: real bloom when the add-on loaded, a CSS glow otherwise
  XR.composer = null;
  if (fx){
    try {
      const rt = new THREE.WebGLRenderTarget(16, 16, { type: THREE.HalfFloatType });
      const comp = new fx.EffectComposer(renderer, rt);
      comp.addPass(new fx.RenderPass(scene, camera));
      XR.bloom = new fx.UnrealBloomPass(new THREE.Vector2(256, 256), .75, .35, .32);
      comp.addPass(XR.bloom); comp.addPass(new fx.OutputPass());
      XR.composer = comp;
    } catch (e){ dbg("xray bloom: " + e.message); }
  }
  cv.classList.toggle("soft", !XR.composer);
  resize();
}
function resize(){ if (!renderer) return; renderer.setSize(innerWidth, innerHeight, false); if (XR.composer){ XR.composer.setPixelRatio(renderer.getPixelRatio()); XR.composer.setSize(innerWidth, innerHeight); } camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); }
function holoMat(color, opacity = 1){
  return new THREE.ShaderMaterial({ vertexShader: HOLO_V, fragmentShader: HOLO_F, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending, uniforms: { color: { value: new THREE.Color(color) }, opacity: { value: opacity }, time: { value: 0 }, hi: { value: 0 } } });
}
function edgeLines(geo, color, opacity){
  return new THREE.LineSegments(new THREE.EdgesGeometry(geo, 20), new THREE.LineBasicMaterial({ color, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false }));
}
function disposeTree(o){ o.traverse(n => { if (n.geometry) n.geometry.dispose(); const m = n.material; if (m){ (Array.isArray(m) ? m : [m]).forEach(mm => { if (mm.uniforms && mm.uniforms.map && mm.uniforms.map.value) mm.uniforms.map.value.dispose(); mm.dispose(); }); } }); }
function clearModel(){
  XR.parts.forEach(p => { if (p.g.parent) p.g.parent.remove(p.g); disposeTree(p.g); p.label.remove(); if (p.card) p.card.remove(); });
  XR.parts = []; XR.expanded = null; XR.grab = null; XR.hover = null; XR.pending = null; XR.show = null; XR.diag = false;
  if (XR.svgL){ XR._ld = XR._hd = null; [XR.svgL, XR.svgH, XR.svgD].forEach(e => e.setAttribute("d", "")); }
  if (shellGroup){ shellGroup.children.slice().forEach(c => { shellGroup.remove(c); disposeTree(c); }); }
  $x("#xrPanel").classList.remove("on"); XR.obj = null; XR.dims = null;
}

/* the object's shell: the real photo, cut out and layered in depth, inside a wireframe of its shape */
function buildShell(info, photo){
  const [y0, x0, y1, x1] = info.box, W = photo.naturalWidth, H = photo.naturalHeight;
  const pad = .05, bx = clamp(x0 / 1000 - pad) * W, by = clamp(y0 / 1000 - pad) * H, bw = (clamp(x1 / 1000 + pad) * W) - bx, bh = (clamp(y1 / 1000 + pad) * H) - by;
  const c = document.createElement("canvas"), k = Math.min(1, 1024 / Math.max(bw, bh));
  c.width = Math.max(8, bw * k); c.height = Math.max(8, bh * k);
  c.getContext("2d").drawImage(photo, bx, by, bw, bh, 0, 0, c.width, c.height);
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
  const aspect = c.width / c.height, pw = aspect >= 1 ? SIZE : SIZE * aspect, ph = aspect >= 1 ? SIZE / aspect : SIZE;
  const pr = info.proportions, depth = clamp(pr[2] / Math.max(pr[0], pr[1], .05), .12, 1) * Math.max(pw, ph) * .6;
  XR.dims = new THREE.Vector3(pw, ph, depth);
  const slices = 4;
  for (let i = 0; i < slices; i++){
    const m = new THREE.ShaderMaterial({ vertexShader: PHOTO_V, fragmentShader: PHOTO_F, transparent: true, depthWrite: false, side: THREE.DoubleSide,
      blending: THREE.AdditiveBlending, uniforms: { map: { value: tex }, opacity: { value: 1 }, time: { value: 0 }, build: { value: 0 }, depth: { value: i / slices } } });
    const plane = new THREE.Mesh(new THREE.PlaneGeometry(pw, ph), m);
    plane.position.z = depth / 2 - (i / (slices - 1)) * depth; plane.userData.slice = i; shellGroup.add(plane);
  }
  let g;
  if (info.shape === "cylinder") g = new THREE.CylinderGeometry(.5, .5, 1, 40, 1);
  else if (info.shape === "sphere") g = new THREE.SphereGeometry(.5, 28, 18);
  else if (info.shape === "capsule") g = new THREE.CapsuleGeometry(.32, .36, 8, 24);
  else g = new THREE.BoxGeometry(1, 1, 1);
  const wire = edgeLines(g, 0x00e5ff, .55); wire.scale.set(pw * 1.02, ph * 1.02, depth * 1.05); wire.userData.wire = true;
  const skin = new THREE.Mesh(g, holoMat(0x00b8e0, .35)); skin.scale.copy(wire.scale); skin.userData.skin = true;
  shellGroup.add(wire, skin);
  XR.buildT = performance.now();
}

/* one part = a glowing shape of its kind + bright edges; size/position from Gemini's layout */
function partGeometry(kind){
  switch (kind){
    case "speaker": case "microphone": case "button": case "motor": case "camera": case "lens": {
      const g = new THREE.CylinderGeometry(.5, .5, 1, 28); g.rotateX(Math.PI / 2); return g; }
    case "coil": return new THREE.TorusGeometry(.4, .09, 10, 40);
    case "antenna": return new THREE.TorusGeometry(.45, .035, 6, 32, Math.PI * 1.4);
    case "cable": { const g = new THREE.CylinderGeometry(.08, .08, 1, 10); g.rotateZ(Math.PI / 2); return g; }
    case "other": return new THREE.IcosahedronGeometry(.5, 1);
    default: return new THREE.BoxGeometry(1, 1, 1);
  }
}
function buildParts(list){
  XR.parts.forEach(p => { if (p.g.parent) p.g.parent.remove(p.g); disposeTree(p.g); p.label.remove(); if (p.card) p.card.remove(); });
  XR.parts = [];
  const D = XR.dims, labels = $x("#xrLabels");
  const ang = d => (Math.atan2(d.pos[1], d.pos[0]) + Math.PI * 2 - .35) % (Math.PI * 2);
  const order = list.map((d, i) => i).sort((x, y) => ang(list[x]) - ang(list[y]));   // ring slots follow each part's real side
  list.forEach((d, i) => {
    const col = KIND_COLOR[d.kind] || 0x9fe8ff, geo = partGeometry(d.kind);
    const g = new THREE.Group(), solid = new THREE.Mesh(geo, holoMat(col)), lines = edgeLines(geo, col, .9);
    const sz = new THREE.Vector3(Math.max(.06, d.size[0] * D.x), Math.max(.06, d.size[1] * D.y), Math.max(.04, d.size[2] * D.z));
    if (["coil", "antenna"].includes(d.kind)){ const s = Math.max(sz.x, sz.y); sz.set(s, s, s); }
    solid.scale.copy(sz); lines.scale.copy(sz); g.add(solid, lines);
    const home = new THREE.Vector3(d.pos[0] * D.x / 2, d.pos[1] * D.y / 2, d.pos[2] * D.z / 2);
    // exploded view: every part fans out around the object in its own direction (its real side if it has
    // one, otherwise evenly spaced), outer layers further out - always visible from the front
    const slot = order.indexOf(i), a = (slot / list.length) * Math.PI * 2 + .35;
    const r = 1.35 + (slot % 2) * .35 + Math.min(d.layer, 3) * .08;
    const spread = new THREE.Vector3(Math.cos(a) * r * 1.25 - d.pos[0] * D.x * .25, Math.sin(a) * r * .72 - d.pos[1] * D.y * .25, (d.layer - 1.5) * .25);
    g.position.copy(home); g.scale.setScalar(.001);
    solid.userData.part = i; partsGroup.add(g);
    const label = document.createElement("div"); label.className = "xrLabel"; label.style.opacity = 0;
    label.style.borderLeftColor = "#" + new THREE.Color(col).getHexString(); label.textContent = d.name.toUpperCase();
    labels.appendChild(label);
    XR.parts.push({ d, g, solid, lines, col: new THREE.Color(col), home, spread, size: sz, label, card: null, info: null, mode: "model", born: performance.now() + i * 70,
      dock: new THREE.Vector3(), scaleT: 1, base: d.kind === "shell" || d.kind === "frame" ? .4 : 1 });
  });
}

/* ---------------- scanning ---------------- */
async function start(photo){
  buildDom();
  if (XR.open) return scan(photo);
  XR.open = true; window.XRAY_OPEN = true; XR.el.classList.add("on");
  try { handNav(null); } catch (e){}
  status("STARTING CAMERA", true);
  const libs = loadLibs();
  cancelAnimationFrame(XR.raf); XR.last = performance.now(); XR.raf = requestAnimationFrame(loop);
  libs.catch(() => status("COULDN'T LOAD THE HOLOGRAM ENGINE (NEEDS INTERNET)"));
  if (!photo){   // (a test photo can be passed in instead of using the camera)
    const v = await ensureCamera();
    if (!v){ status("X-RAY NEEDS THE CAMERA — ALLOW IT IN THE BROWSER"); return; }
    cameraQuality(true);
    for (const vid of [$x("#xrCam video"), $x("#xrStage video")]){ vid.srcObject = motion.stream; vid.play().catch(() => {}); }
  }
  return scan(photo);
}
async function scan(photo){
  const id = ++XR.scanId, stage = $x("#xrStage"), img = stage.querySelector("img"), vid = stage.querySelector("video"), box = stage.querySelector(".box");
  if (renderer) clearModel();
  $x("#xrRetry").style.display = "none"; $x("#xrName").textContent = "SCANNING…"; $x("#xrSub").textContent = ""; badges([]);
  stage.className = "on"; img.style.display = "none"; vid.style.display = "block"; box.style.display = "none";
  if (!photo){
    status("HOLD THE OBJECT UP TO THE CAMERA");
    say("Hold it up to the camera.");
    const cnt = $x("#xrCount"); cnt.style.display = "block";
    for (const n of ["3", "2", "1"]){ cnt.textContent = n; await wait(850); if (id !== XR.scanId || !XR.open) return; }
    cnt.style.display = "none";
  }
  const shot = photo || await grabFrame();
  if (id !== XR.scanId || !XR.open) return;
  if (!shot){ status("COULDN'T TAKE A PHOTO — CHECK THE CAMERA"); $x("#xrRetry").style.display = "block"; return; }
  img.src = shot; img.style.display = "block"; vid.style.display = "none"; stage.classList.add("scanning");
  status("IDENTIFYING", true);
  let info;
  try { info = await api("/api/xray/identify", { image: shot }); } catch (e){ info = { error: "July isn't answering." }; }
  if (id !== XR.scanId || !XR.open) return;
  stage.classList.remove("scanning");
  if (info.error || !info.found){
    const why = info.error ? "I couldn't analyse that: " + info.error : "I couldn't make out an object. Hold it closer, in good light, and keep your fingers off the front of it.";
    status(info.error ? "SCAN FAILED" : "NOTHING FOUND"); say(why); $x("#xrRetry").style.display = "block"; $x("#xrName").textContent = "—"; return;
  }
  // flash the box where Gemini found it, then the photo dissolves into the hologram
  const [y0, x0, y1, x1] = info.box;
  Object.assign(box.style, { display: "block", left: x0 / 10 + "%", top: y0 / 10 + "%", width: (x1 - x0) / 10 + "%", height: (y1 - y0) / 10 + "%" });
  XR.obj = info;
  $x("#xrName").textContent = info.name;
  $x("#xrSub").textContent = info.summary;
  badges([[info.category.toUpperCase()], [info.confidence.toUpperCase() + " CONFIDENCE", info.confidence === "high" ? "g" : info.confidence === "low" ? "w" : ""]]);
  status("BUILDING HOLOGRAM", true);
  try { await loadLibs(); } catch (e){}
  if (!THREE || !renderer){ status("COULDN'T LOAD THE HOLOGRAM ENGINE (NEEDS INTERNET)"); $x("#xrRetry").style.display = "block"; return; }
  await img.decode().catch(() => {});
  await wait(450);
  if (id !== XR.scanId || !XR.open) return;
  stage.className = "";
  buildShell(info, img);
  XR.explode = XR.explodeT = 0; XR.voiceExplode = null; XR.yaw = XR.yawT = -.5; XR.auto = true;
  const art = /^[aeiou]/i.test(info.name) ? "an" : "a";
  say(`That's ${/^(the|a|an) /i.test(info.name) ? "" : art + " "}${info.name}. Open your left hand to look inside.`);
  status("READING WHAT'S INSIDE", true);
  // quick parts list first (hologram opens fast), detailed teardown in the background
  const body = { name: info.name, category: info.category, scan: info.scan };
  const quick = api("/api/xray/parts", body), deep = api("/api/xray/parts", { ...body, deep: true });
  let q; try { q = await quick; } catch (e){ q = { error: "no answer" }; }
  if (id !== XR.scanId || !XR.open) return;
  if (!q.error && q.parts && q.parts.length){ buildParts(q.parts); partsReady(q, false); }
  deep.then(dp => {
    if (id !== XR.scanId || !XR.open || dp.error || !dp.parts || dp.parts.length < 3) return;
    if (!XR.parts.length){ buildParts(dp.parts); partsReady(dp, true); } else XR.pending = dp;   // swap in when your hands are free
  }).catch(() => {});
  if (q.error || !q.parts || !q.parts.length) status("STILL WORKING OUT THE INSIDE…", true);
}
function partsReady(r, deep){
  XR.deep = deep;
  const est = r.parts.filter(p => p.estimated).length;
  const b = [[XR.obj.category.toUpperCase()], [XR.obj.confidence.toUpperCase() + " CONFIDENCE", XR.obj.confidence === "high" ? "g" : XR.obj.confidence === "low" ? "w" : ""],
    [`${r.parts.length} PARTS`, "g"], [deep ? "DETAILED TEARDOWN" : "QUICK SCAN"]];
  if (est) b.push([`${est} ESTIMATED`, "w"]);
  badges(b);
  if (r.note) $x("#xrSub").textContent = XR.obj.summary + " " + r.note;
  status(deep ? "DETAILED TEARDOWN READY" : "OPEN YOUR LEFT HAND TO SEE INSIDE");
  if (deep) hint("🔬 DETAILED TEARDOWN");
}
function applyPending(){
  if (!XR.pending || XR.grab || XR.expanded || XR.show || XR.parts.some(p => p.mode !== "model")) return;
  const dp = XR.pending; XR.pending = null; buildParts(dp.parts); partsReady(dp, true);
}

/* ---------------- grabbing parts ---------------- */
function pick(){
  if (!renderer || !XR.parts.length) return null;
  const ndc = new THREE.Vector2(XR.cur.x / innerWidth * 2 - 1, -(XR.cur.y / innerHeight) * 2 + 1);
  raycaster.setFromCamera(ndc, camera);
  const meshes = XR.parts.filter(p => p.mode !== "held" && performance.now() > p.born).map(p => p.solid);
  const hit = raycaster.intersectObjects(meshes, false)[0];
  if (hit) return XR.parts[hit.object.userData.part];
  // forgiving: nearest part centre on screen within 46px
  let best = null, bd = 46;
  for (const p of XR.parts){ if (p.mode === "held") continue; const s = toScreen(p.g); const dd = Math.hypot(s.x - XR.cur.x, s.y - XR.cur.y); if (dd < bd){ bd = dd; best = p; } }
  return best;
}
const _v = () => new THREE.Vector3();
function toScreen(obj, up = 0){ const v = obj.getWorldPosition(_v()); v.y += up; v.project(camera); return { x: (v.x + 1) / 2 * innerWidth, y: (1 - v.y) / 2 * innerHeight, z: v.z }; }
function cursorWorld(dist){
  const ndc = new THREE.Vector2(XR.cur.x / innerWidth * 2 - 1, -(XR.cur.y / innerHeight) * 2 + 1);
  raycaster.setFromCamera(ndc, camera); return raycaster.ray.at(dist, _v());
}
function pinchDown(){
  const now = performance.now();
  if (XR.expanded){ const p = pick(); if (p !== XR.expanded) closePanel(); return; }
  const p = pick();
  XR.grab = { p, t: now, x: XR.cur.x, y: XR.cur.y, moved: false, armed: false };
  if (p && p.mode === "model") pickUp(p);
}
// a picked-up part grows a little, but a big one (like the whole outer shell) never fills the screen
const fit = (p, want, most) => Math.min(want, most / Math.max(p.size.x, p.size.y, p.size.z, .01));
function pickUp(p){
  scene.attach(p.g); p.mode = "held"; p.dist = camera.position.distanceTo(p.g.getWorldPosition(_v()));
  p.scaleT = fit(p, 1.6, 1.1); if (p.card){ p.card.remove(); p.card = null; } XR.auto = false;
}
function pinchMove(){
  const g = XR.grab; if (!g || !g.p) return;
  if (!g.moved && Math.hypot(XR.cur.x - g.x, XR.cur.y - g.y) > 38){ g.moved = true; if (g.p.mode === "docked") pickUp(g.p); }
  if (g.p.mode === "docked" && !g.moved){
    const k = clamp((performance.now() - g.t - 150) / 550);
    $x("#xrCursor").style.setProperty("--p", (k * 100).toFixed(0) + "%");
    if (k >= 1 && !g.armed){ g.armed = true; g.p.scaleT = fit(g.p, 2.1, 1.4); hint("✋ OPEN YOUR HAND"); }
  }
}
function pinchUp(){
  const g = XR.grab; XR.grab = null; $x("#xrCursor").style.setProperty("--p", "0%");
  if (!g || !g.p) return;
  const p = g.p;
  if (p.mode === "held") dock(p);
  else if (p.mode === "docked"){ if (g.armed) expand(p); else if (XR.cur.src === "hand" && performance.now() - g.t < 380) putBack(p); }
}
function dock(p){
  p.mode = "docked"; p.dock.copy(p.g.position); p.scaleT = fit(p, 1.5, 1.0);
  const c = document.createElement("div"); c.className = "xrCard"; p.card = c; $x("#xrLabels").appendChild(c);
  fillCard(p); loadInfo(p).then(() => fillCard(p));
}
function fillCard(p){
  if (!p.card) return; const d = p.d, i = p.info;
  p.card.innerHTML = `<h4>${esc(d.name)}</h4><div class="m">${esc(d.model || d.kind.toUpperCase())}${d.estimated ? " · ESTIMATED" : ""}</div>
    <div class="t">${esc(i && !i.error ? i.what.split(/(?<=\.)\s/)[0] : i && i.error ? d.role : d.role + " …")}</div>
    <div class="tip">PINCH &amp; HOLD · THEN OPEN HAND</div>`;
}
function loadInfo(p){
  if (!p.infoP) p.infoP = api("/api/xray/part", { name: XR.obj.name, part: p.d.name, model: p.d.model, role: p.d.role })
    .then(r => { p.info = r; return r; }).catch(() => { p.info = { error: true }; p.infoP = null; });
  return p.infoP;
}
function putBack(p){
  partsGroup.attach(p.g); p.mode = "model"; p.scaleT = 1; if (p.card){ p.card.remove(); p.card = null; }
}
function expand(p){
  if (XR.expanded && XR.expanded !== p) closePanel();
  XR.expanded = p; p.mode = "expanded"; p.scaleT = 3.2;
  if (p.card){ p.card.remove(); p.card = null; }
  const panel = $x("#xrPanel"); panel.classList.add("on"); renderPanel(p);
  if (!p.info || p.info.error) loadInfo(p).then(() => XR.expanded === p && renderPanel(p, true));
  else speakPart(p);
}
function renderPanel(p, fresh){
  const d = p.d, i = p.info, panel = $x("#xrPanel");
  const col = "#" + new THREE.Color(KIND_COLOR[d.kind] || 0x9fe8ff).getHexString();
  if (!i){ panel.innerHTML = `<div class="k" style="color:${col}">${esc(d.kind.toUpperCase())} · ${esc(XR.obj.name.toUpperCase())}</div><h2>${esc(d.name)}</h2>
    <div class="sub">${esc(d.model)}</div><p>${esc(d.role)}</p><p><b>LOADING</b>Pulling up everything about this part…</p>`; return; }
  if (i.error){ panel.innerHTML = `<h2>${esc(d.name)}</h2><p>${esc(d.role)}</p><p>Couldn't load more details right now.</p>`; return; }
  panel.innerHTML = `<span class="x">FIST OR ESC TO CLOSE</span>
    <div class="k" style="color:${col}">${esc(d.kind.toUpperCase())} · ${esc(XR.obj.name.toUpperCase())}</div>
    <h2>${esc(i.title)}${i.estimated || d.estimated ? '<span class="est">ESTIMATED</span>' : ""}</h2><div class="sub">${esc(i.subtitle || d.model)}</div>
    <p><b>WHAT IT IS</b>${esc(i.what)}</p><p><b>HOW IT WORKS</b>${esc(i.how)}</p>
    ${i.specs.length ? `<table>${i.specs.map(s => `<tr><td>${esc(s[0])}</td><td>${esc(s[1])}</td></tr>`).join("")}</table>` : ""}
    ${i.connects ? `<p><b>CONNECTS TO</b>${esc(i.connects)}</p>` : ""}${i.fact ? `<p class="fact"><b>DID YOU KNOW</b>${esc(i.fact)}</p>` : ""}`;
  panel.querySelector(".x").onclick = closePanel;
  if (fresh) speakPart(p);
}
function speakPart(p){ const i = p.info; if (i && !i.error && voiceOn) speak(`${i.title}. ${i.what}`); }
function closePanel(){
  const p = XR.expanded; XR.expanded = null; $x("#xrPanel").classList.remove("on");
  if (XR.diag){ XR.diag = false; XR.show = null; }
  if (p){ p.mode = "docked"; p.scaleT = fit(p, 1.5, 1.0); const c = document.createElement("div"); c.className = "xrCard"; p.card = c; $x("#xrLabels").appendChild(c); fillCard(p); }
  try { speechSynthesis.cancel(); } catch (e){}
}

/* ---------------- hands ---------------- */
const d2 = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);   // flat distance: the camera's depth guess is too noisy
function openness(lm){ const s = d2(lm[0], lm[9]) || .1; return [8, 12, 16, 20].reduce((a, i) => a + d2(lm[0], lm[i]), 0) / 4 / s; }
const fx = oneEuro(1.0, .03), fy = oneEuro(1.0, .03);
function mouseCursor(e){ XR.cur.x = e.clientX; XR.cur.y = e.clientY; XR.cur.src = "mouse"; XR.cur.on = true;
  const dr = XR.mouseDrag; if (dr && !XR.grab?.p){ if (Math.abs(e.clientX - dr.x) > 4) dr.moved = true; XR.yawT = dr.yaw + (e.clientX - dr.x) * .01; XR.auto = false; } }
function trackHands(now){
  const v = $x("#xrCam video");
  if (!handsModel || v.readyState < 2 || v.currentTime === XR.lastVT) return;
  XR.lastVT = v.currentTime;
  let r; try { r = handsModel.detectForVideo(v, now); } catch (e){ return; }
  handFrame(r, now);
}
function handFrame(r, now){
  const cv = $x("#xrCam canvas"), cx = cv.getContext("2d"); cx.clearRect(0, 0, cv.width, cv.height);
  // which hand is which: the model's left/right label flickers, so also use where each hand was a moment ago
  const hands = (r.landmarks || []).map((lm, i) => {
    const hd = (r.handedness || r.handednesses || [])[i], label = hd && hd[0] ? hd[0].categoryName : "Right";
    let side = label === "Left" ? "R" : "L";            // the model assumes a mirrored image; webcams aren't
    if (XR.flip) side = side === "L" ? "R" : "L";
    return { lm, side, x: 1 - lm[0].x, y: lm[0].y };
  });
  const near = (h, k) => XR.hlast && XR.hlast[k] && now - XR.hlast[k].t < 400 && Math.hypot(h.x - XR.hlast[k].x, h.y - XR.hlast[k].y) < .14;
  if (hands.length >= 2){
    hands.sort((a, b) => a.x - b.x);                     // two hands: the one on the right of the screen is your right hand
    hands[0].side = XR.flip ? "R" : "L"; hands[hands.length - 1].side = XR.flip ? "L" : "R";
  } else if (hands.length === 1){
    const h = hands[0];
    if (near(h, "R") && !near(h, "L")) h.side = "R"; else if (near(h, "L") && !near(h, "R")) h.side = "L";
  }
  XR.hlast = XR.hlast || {};
  let L = null, R = null;
  hands.forEach(h => {
    if (h.side === "L" && !L) L = h.lm; else if (h.side === "R" && !R) R = h.lm;
    XR.hlast[h.side] = { x: h.x, y: h.y, t: now };
    cx.fillStyle = h.side === "L" ? "#ffb547" : "#3dffa8";
    h.lm.forEach(p => { cx.beginPath(); cx.arc(p.x * cv.width, p.y * cv.height, 2.6, 0, 7); cx.fill(); });
  });
  // LEFT: openness = explode, sideways movement = turn
  if (L){
    const o = openness(L);
    XR.explodeT = clamp((o - 1.25) / (1.8 - 1.25)); XR.voiceExplode = null;
    const x = 1 - L[9].x;
    if (!XR.left){ XR.left = { x0: x, yaw0: XR.yawT }; XR.auto = false; }
    XR.yawT = XR.left.yaw0 + (x - XR.left.x0) * 5.5;
  } else XR.left = null;
  // RIGHT: the index knuckle drives the cursor (it stays put when you pinch, unlike the fingertips); pinch to grab
  if (R){
    const c = (typeof NAV !== "undefined" && NAV.center) || { x: .5, y: .45 }, reach = (typeof REACH !== "undefined" && REACH) || { w: .46, h: .4 };
    const ax = 1 - R[5].x, ay = R[5].y;
    const gx = clamp((ax - c.x) / reach.w + .5), gy = clamp((ay - c.y) / reach.h + .5);
    let px = fx(gx * innerWidth, now), py = fy(gy * innerHeight, now);
    if (!XR.cur.on || XR.cur.src !== "hand" || XR.hx === undefined){ XR.hx = px; XR.hy = py; }
    const dx = px - XR.hx, dy = py - XR.hy, dd = Math.hypot(dx, dy), DZ = 3;         // tiny tremors don't move it
    if (dd > DZ){ XR.hx += dx * (1 - DZ / dd); XR.hy += dy * (1 - DZ / dd); }
    XR.hist = (XR.hist || []).filter(h => now - h[0] < 160); XR.hist.push([now, XR.hx, XR.hy]);
    if (!(XR.freeze > now)){ XR.cur.x = XR.hx; XR.cur.y = XR.hy; }
    XR.cur.src = "hand"; XR.cur.on = true; XR.cur.seen = now;
    // pinch: thumb tip to index tip, flat (depth is noisy), compared with the size of your palm
    const palm = Math.max(d2(R[0], R[5]), d2(R[5], R[17]), .02), pd = d2(R[4], R[8]) / palm;
    if (!XR.pinch){ XR.pc = pd < .3 ? XR.pc + 1 : 0;
      if (XR.pc >= 2){
        const h = XR.hist[0]; if (h){ XR.cur.x = h[1]; XR.cur.y = h[2]; }          // grab what was under the cursor before the fingers closed
        XR.freeze = now + 160; XR.pinch = true; XR.po = 0; pinchDown(); } }
    else { XR.po = pd > .5 ? XR.po + 1 : 0; if (XR.po >= 3){ XR.pinch = false; pinchUp(); } }
    // a fist closes the big card
    if ((XR.expanded || XR.diag) && openness(R) < 1.12){ if (++XR.fist > 8){ XR.fist = 0; closePanel(); } } else XR.fist = 0;
  } else if (XR.cur.src === "hand" && now - XR.cur.seen > 400){
    XR.cur.on = false; if (XR.pinch){ XR.pinch = false; pinchUp(); } fx.reset(); fy.reset(); XR.hx = undefined; XR.hist = [];
  }
}

/* ---------------- frame loop ---------------- */
function loop(now){
  if (!XR.open) return;
  XR.raf = requestAnimationFrame(loop);
  const dt = Math.min(.05, (now - XR.last) / 1000); XR.last = now;
  trackHands(now);
  const cur = $x("#xrCursor");
  cur.classList.toggle("on", XR.cur.on && XR.cur.src === "hand");
  cur.style.transform = `translate3d(${XR.cur.x}px,${XR.cur.y}px,0)`;
  if (XR.grab) pinchMove();
  if (!renderer){ return; }
  const t = (now - XR.t0) / 1000, k = 1 - Math.exp(-dt * 7);
  if (XR.voiceExplode != null) XR.explodeT = XR.voiceExplode;
  XR.explode += (XR.explodeT - XR.explode) * k;
  if (XR.auto && !XR.grab) XR.yawT += dt * (XR.explode > .4 ? .08 : .3);
  XR.yaw += (XR.yawT - XR.yaw) * (1 - Math.exp(-dt * 6));
  root.rotation.set(XR.pitch, XR.yaw, 0);
  root.position.y = Math.sin(t * .9) * .05;
  XR.dust.rotation.y = t * .02; XR.ring.rotation.z = t * .2;
  const ex = XR.explode, dim = XR.expanded ? .25 : 1;
  if (XR.hud){   // HUD rings turn at different speeds and open out with the exploded view
    const [h1, h2, h3, h4] = XR.hudRings;
    h1.rotation.y = t * .12; h2.rotation.y = -t * .2; h3.rotation.z = t * .25; h4.rotation.z = -t * .16;
    XR.hud.scale.setScalar(1 + ex * .12); XR.hud.rotation.y = XR.yaw * .35;
    const hv = (XR.parts.length ? 1 : .55) * dim; XR.hudRings.forEach((r, i) => r.material.opacity += (([.5, .6, .35, .28][i] * hv) - r.material.opacity) * k);
    XR.beam.material.uniforms.time.value = t; XR.beam.material.uniforms.opacity.value = dim * (1 - ex * .4);
  }
  // shell: photo slices build up from the bottom, fade as the object opens
  const build = XR.buildT ? clamp((now - XR.buildT) / 1300) : 0;
  shellGroup.children.forEach(c => {
    const u = c.material.uniforms;
    if (c.userData.slice !== undefined){ u.time.value = t; u.build.value = build; u.opacity.value = (1 - ex * .78) * dim * (c.userData.slice ? .5 : 1);
      c.scale.setScalar(1 + ex * .08); }
    else if (c.userData.wire){ c.material.opacity = (.55 - ex * .3) * dim * build; }
    else if (c.userData.skin){ u.time.value = t; u.opacity.value = (.35 - ex * .2) * dim * build; }
  });
  // parts
  if (XR.pending) applyPending();
  const hov = (XR.grab && XR.grab.p) || (XR.cur.on ? pick() : null);
  if (hov !== XR.hover){ XR.hover = hov; }
  $x("#xrCursor").classList.toggle("hov", !!hov && !XR.pinch); $x("#xrCursor").classList.toggle("pin", XR.pinch);
  const inside = .25 + ex * .75, sh = XR.show;
  XR.parts.forEach(p => {
    const appear = clamp((now - p.born) / 500);
    const marked = !!sh && (p === sh.cur || sh.hi.has(p));
    p.solid.material.uniforms.time.value = t;
    p.solid.material.uniforms.hi.value += ((p === hov ? 1 : marked ? .55 : 0) - p.solid.material.uniforms.hi.value) * k;   // marked parts glow softly (bloom turns full glow into a white blob)
    let op = 1, sc = p.scaleT;
    if (p.mode === "model"){
      // build mode: parts wait outside and fly into place one by one; diagnosis: everything open, suspects lit up
      const e2 = sh && sh.kind === "build" ? (sh.built.has(p) ? 0 : 1) : ex;
      const target = _v().copy(p.home).addScaledVector(p.spread, e2 * 1.3);
      p.g.position.lerp(target, k); op = inside * dim; p.g.rotation.set(0, 0, 0);
      if (sh) op = marked ? .95 : sh.kind === "build" && sh.built.has(p) ? .8 : .2;
      if (sh && sh.kind === "fault" && marked) sc *= 1 + .06 * Math.sin(t * 4);
    } else if (p.mode === "held"){
      p.g.position.lerp(cursorWorld(p.dist), 1 - Math.exp(-dt * 16)); p.g.rotation.y += dt * .8; op = 1.2;
    } else if (p.mode === "docked"){
      p.g.position.lerp(p.dock, k); p.g.rotation.y += dt * .5; op = 1.1 * (XR.expanded ? .4 : 1);
    } else if (p.mode === "expanded"){
      const show = _v().set(-camera.aspect * 1.05, 0, 2.2); p.g.position.lerp(show, k); p.g.rotation.y += dt * .6; p.g.rotation.x = Math.sin(t * .7) * .25; op = 1.4;
      const big = 1.7 / Math.max(p.size.x, p.size.y, p.size.z); sc = Math.min(big, 6);
    }
    const s = p.g.scale.x + (sc * appear - p.g.scale.x) * k; p.g.scale.setScalar(Math.max(.001, s));
    p.solid.material.uniforms.opacity.value = op * appear * p.base; p.lines.material.opacity = Math.min(1, op * appear);
    p.lines.material.color.copy(p.col).lerp(sh && sh.kind === "fault" && marked ? FAULT : AMBER, p.solid.material.uniforms.hi.value);
    // labels
    const sp = toScreen(p.g, p.size.y * s * .5 + .05);
    const show = p.mode === "model" && appear >= 1 && !XR.expanded && (sh ? marked || p === hov : (ex > .5 || p === hov));
    p.label.style.opacity = show ? (p === hov || marked ? 1 : clamp((ex - .5) * 3) * .9) : 0;
    p.label.classList.toggle("hi", p === hov || marked);
    p._lx = sp.x; p._ly = sp.y; p._ls = show;
    if (p.card){ const cp = toScreen(p.g); p.card.style.left = cp.x + "px"; p.card.style.top = cp.y + "px"; }
  });
  // keep labels readable: nudge overlapping ones apart and keep them on screen
  const placed = [], W = innerWidth, H = innerHeight;
  XR.parts.filter(p => p._ls).sort((a, b) => a._ly - b._ly).forEach(p => {
    const w = (p.label.offsetWidth || 120) + 10;
    let x = Math.max(w / 2 + 8, Math.min(W - w / 2 - 8, p._lx)), y = Math.max(x - w / 2 < 800 ? 186 : 34, Math.min(H - 20, p._ly));   // stay clear of the title + badges
    for (let n = 0; n < 8; n++){
      const hit = placed.find(q => Math.abs(q.x - x) < (q.w + w) / 2 && Math.abs(q.y - y) < 22);
      if (!hit) break;
      y = hit.y + 23;
    }
    placed.push({ x, y, w });
    p._lx = x; p._ly = y;
  });
  // callouts: a thin line from each part to its label, like an engineering hologram
  let ld = "", dd = "", hd = "";
  XR.parts.forEach(p => {
    p.label.style.transform = `translate(-50%,-100%) translate3d(${p._lx}px,${p._ly}px,0)`;
    if (!p._ls || +p.label.style.opacity < .25) return;
    const c = toScreen(p.g), lx = p._lx, ly = p._ly + 1;
    const mx = c.x + (lx - c.x) * .35, seg = `M${c.x.toFixed(1)} ${c.y.toFixed(1)}L${mx.toFixed(1)} ${ly.toFixed(1)}L${lx.toFixed(1)} ${ly.toFixed(1)}`;
    if (p === XR.hover) hd += seg; else ld += seg;
    dd += `M${(c.x - 2).toFixed(1)} ${(c.y - 2).toFixed(1)}h4v4h-4z`;
  });
  if (ld !== XR._ld || hd !== XR._hd){ XR._ld = ld; XR._hd = hd; XR.svgL.setAttribute("d", ld); XR.svgH.setAttribute("d", hd); XR.svgD.setAttribute("d", dd); }
  if (XR.composer) XR.composer.render(); else renderer.render(scene, camera);
}

/* ---------------- build mode + "what's wrong with it?" ---------------- */
const partList = () => XR.parts.map(p => ({ id: p.d.id, name: p.d.name, role: p.d.role }));
async function sayWait(line){
  if (!line) return wait(900);
  addMsg("j", esc(line)); const t0 = Date.now();
  if (voiceOn){ try { await speak(line); } catch (e){} }
  const least = 1400 + line.length * 40 - (Date.now() - t0);      // time to read it when the voice is off
  if (least > 0) await wait(least);
}
function clearStage(){ closePanel(); XR.parts.forEach(p => p.mode !== "model" && putBack(p)); }
async function buildMode(){
  if (!XR.parts.length || !XR.obj) return say("Give me a second, I'm still working out what's inside.");
  clearStage();
  const show = XR.show = { kind: "build", cur: null, hi: new Set(), built: new Set() };
  XR.voiceExplode = 1; XR.auto = false; status("WORKING OUT HOW IT GOES TOGETHER", true); hint("🔧 BUILD MODE");
  let r; try { r = await api("/api/xray/assembly", { name: XR.obj.name, parts: partList() }); } catch (e){ r = { error: "July isn't answering." }; }
  if (XR.show !== show || !XR.open) return;
  if (r.error || !r.steps || !r.steps.length){ XR.show = null; XR.voiceExplode = null; status(""); return say("I couldn't work out how it goes together right now."); }
  await wait(700);
  for (let i = 0; i < r.steps.length; i++){
    const st = r.steps[i], p = XR.parts.find(q => q.d.id === st.id);
    if (!p) continue;
    show.cur = p; status(`STEP ${i + 1} OF ${r.steps.length} · ${p.d.name.toUpperCase()}`);
    await sayWait(st.say || p.d.name + ".");
    if (XR.show !== show || !XR.open) return;
    show.built.add(p);                 // stays labelled while it flies into place
    await wait(650);
    if (XR.show !== show || !XR.open) return;
  }
  show.cur = null; XR.voiceExplode = 0; XR.auto = true; status("ASSEMBLED");
  await sayWait(r.tip ? "All together. " + r.tip : "And that's how it all goes together.");
  if (XR.show === show){ XR.show = null; XR.voiceExplode = null; }
}
async function diagnose(problem){
  problem = (problem || "").replace(/\b(\w+) (s|t|re|ll|ve|d|m)\b/g, "$1'$2");      // "won t" -> "won't"
  if (!XR.parts.length || !XR.obj) return say("Give me a second, I'm still working out what's inside.");
  clearStage();
  const show = XR.show = { kind: "fault", cur: null, hi: new Set(), built: new Set() };
  XR.voiceExplode = 1; status("LOOKING FOR THE PROBLEM", true); hint("🩺 DIAGNOSING");
  let r; try { r = await api("/api/xray/diagnose", { name: XR.obj.name, parts: partList(), scan: XR.obj.scan, problem }); } catch (e){ r = { error: "July isn't answering." }; }
  if (XR.show !== show || !XR.open) return;
  if (r.error){ XR.show = null; XR.voiceExplode = null; status(""); return say("I couldn't check that right now: " + r.error); }
  const sus = (r.suspects || []).map(s => ({ ...s, p: XR.parts.find(q => q.d.id === s.id) })).filter(s => s.p);
  sus.forEach(s => show.hi.add(s.p));
  status(sus.length ? `${sus.length} LIKELY CAUSE${sus.length > 1 ? "S" : ""}` : "NO CLEAR CULPRIT");
  const panel = $x("#xrPanel");
  panel.innerHTML = `<span class="x">FIST OR ESC TO CLOSE</span>
    <div class="k" style="color:#ff6b6b">DIAGNOSIS · ${esc(XR.obj.name.toUpperCase())}</div>
    <h2>What's probably wrong<span class="est">ESTIMATED</span></h2><div class="sub">“${esc(r.problem)}”</div>
    <p><b>MOST LIKELY</b>${esc(r.summary)}</p>
    ${sus.length ? `<table>${sus.map(s => `<tr><td>${esc(s.p.d.name)}</td><td>${esc(s.why)}</td></tr>`).join("")}</table>` : ""}
    ${r.checks && r.checks.length ? `<p><b>TRY THIS FIRST</b>${r.checks.map((c, i) => `${i + 1}. ${esc(c)}`).join("<br>")}</p>` : ""}
    ${r.fix ? `<p><b>USUAL FIX</b>${esc(r.fix)}</p>` : ""}
    ${r.safety ? `<p class="fact"><b>SAFETY</b>${esc(r.safety)}</p>` : ""}`;
  panel.querySelector(".x").onclick = closePanel;
  panel.classList.add("on"); XR.diag = true;
  say(r.summary || "I couldn't pin it on one part. Have a look at the checks.");
}

/* ---------------- open / close / voice ---------------- */
function close(){
  if (!XR.open) return;
  XR.open = false; window.XRAY_OPEN = false; XR.scanId++; cancelAnimationFrame(XR.raf);
  if (renderer) clearModel();
  XR.el.classList.remove("on"); $x("#xrStage").className = ""; $x("#xrCount").style.display = "none";
  for (const vid of XR.el.querySelectorAll("video")) vid.srcObject = null;
  XR.pinch = false; XR.grab = null; XR.left = null;
  try { cameraQuality(FEAT.gestures && HANDMODE === "pointer"); } catch (e){}
  try { speechSynthesis.cancel(); } catch (e){}
}
function findPart(words){
  const w = words.replace(/\b(the|a|an|this|that|part|thing|one)\b/g, " ").trim();
  if (!w) return null;
  let best = null, bs = 0;
  for (const p of XR.parts){
    const name = (p.d.name + " " + p.d.model + " " + p.d.kind).toLowerCase();
    const sc = w.split(/\s+/).filter(x => x.length > 1 && name.includes(x)).length;
    if (sc > bs){ bs = sc; best = p; }
  }
  return best;
}
function command(t){
  const open = XR.open;
  if (!open){
    if (/^(july )?(scan|x ?ray) (this|it|that)( (object|thing|product|device|gadget))?( please)?$|^(july )?what (is|s) (this|that)( (thing|object|device|gadget|product))?$|\bx ?ray (mode|scan|vision)\b|\bscan (this|the|my) (object|product|thing|device|gadget|phone|controller)\b|\bshow me (what s )?inside (this|it)\b/.test(t)){ start(); return true; }
    return false;
  }
  if (/\b(close|exit|stop|quit|end|leave) (the )?(scan|x ?ray|hologram|scanner)\b|^(close|exit|done|that s all)$/.test(t)){ say("Closing the scan."); close(); return true; }
  if (/\b(scan again|rescan|re scan|new scan|scan (another|something else|this one)|next object)\b/.test(t)){ scan(); return true; }
  if (/\b(close (the )?(card|panel|details|diagnosis)|go back)\b/.test(t)){ closePanel(); return true; }
  if (/\b(stop|cancel|skip) (the )?(build(ing)?|assembly|steps|diagnos\w*)\b/.test(t)){ XR.show = null; XR.voiceExplode = null; closePanel(); status(""); return true; }
  if (/\bhow (is|s|does|do|would) (it|this|that|you|i|they) (go together|get put together|put together|put it together|built|build it|assembled|assemble it|made)\b|\bshow me how (it s|it is|it goes|to|you|they)\b.*\b(together|built|build|assembled?|made)\b|\b(build|assembly) (mode|steps|order)\b|\bstep by step\b/.test(t)){ buildMode(); return true; }
  if (/\b(what s|what is|whats) (wrong|broken|the problem)\b|\b(diagnose|troubleshoot)\b|\bwhy (is it|isn t it|won t it|doesn t it|does it|can t it|is this|isn t this|won t this|doesn t this)\b|\b(it s|it is|this is|it was) (broken|not working|dead|faulty)\b|\b(it|this) (won t|doesn t|isn t|can t|stopped|keeps|will not|does not)\b|\bnot working\b|\bstopped working\b/.test(t)){ diagnose(t); return true; }
  if (/\b(swap|switch|flip) (my )?hands\b/.test(t)){ XR.flip = !XR.flip; localStorage.setItem("july.xr.flip", XR.flip ? "1" : "0"); say("Okay, I swapped left and right."); return true; }
  if (/\b(explode|open it|open (it )?up|show (me )?(the )?inside|take it apart|break it (down|open)|exploded view)\b/.test(t)){ XR.voiceExplode = 1; hint("💥 EXPLODED VIEW"); return true; }
  if (/\b(close it|put it (back )?together|collapse|assemble|reassemble|put (them|it|everything) back)\b/.test(t)){
    XR.voiceExplode = 0; closePanel(); XR.parts.forEach(p => p.mode === "docked" && putBack(p)); return true; }
  if (/\b(rotate|spin|turn it)\b/.test(t)){ XR.auto = !XR.auto; return true; }
  const m = t.match(/\b(?:tell me (?:more )?about|what (?:is|s|does)|show me|explain|expand|zoom (?:in )?on|details (?:on|of|for)|open)\s+(.+)/);
  if (m){ const p = findPart(m[1]); if (p){ if (p.mode === "model"){ scene.attach(p.g); p.mode = "docked"; p.dock.copy(p.g.position); } expand(p); return true; } }
  return false;
}
window.XRAY = { start, close, command, isOpen: () => XR.open, _state: XR, _t: { pickUp, dock, expand, putBack, closePanel, buildMode, diagnose, handFrame } };
if (/[?&]scan=1/.test(location.search)) setTimeout(start, /[?&]noboot/.test(location.search) ? 900 : 4200);
