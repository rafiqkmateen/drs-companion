/* DRS Companion web front end. Draws everything from /api/state; every state string goes in
   through textContent, never innerHTML. Opened as a file, it uses built-in sample state picked by
   the #hash so every screen can be photographed. */
(function () {
'use strict';
const FILE = location.protocol === 'file:';
const TOKEN = new URLSearchParams(location.search).get('t') || '';
const HASH = location.hash.slice(1);
const app = document.getElementById('app');
/* The target length's limits (logic/cutlist.py MIN_TARGET_SECONDS, MAX_TARGET_SECONDS). */
const MIN_TARGET = 1, MAX_TARGET = 3600;
/* The Drone color file menu's "no color file" choice. */
const NO_LUT = 'None (no color file)';

/* ---------- small DOM helpers ---------- */
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  if (props) for (const k in props) {
    const v = props[k];
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = String(v);
    else if (k === 'style') e.style.cssText = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'value') e.value = v;
    else if (k === 'checked' || k === 'disabled' || k === 'selected') e[k] = !!v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    e.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}
const t = s => document.createTextNode(s == null ? '' : String(s));
function btn(label, onclick, cls, off) {
  return h('button', { class: 'btn' + (cls ? ' ' + cls : '') + (off ? ' off' : ''), disabled: !!off, onclick: off ? null : onclick, type: 'button' }, label);
}
function sw(on, onclick, off) {
  return h('button', { class: 'sw' + (on ? ' on' : '') + (off ? ' off' : ''), disabled: !!off, type: 'button', role: 'switch', 'aria-checked': on ? 'true' : 'false', onclick: off ? null : onclick });
}
function box(on, onclick, off) {
  return h('button', { class: 'box' + (on ? ' on' : '') + (off ? ' off' : ''), disabled: !!off, type: 'button', role: 'checkbox', 'aria-checked': on ? 'true' : 'false', onclick: off ? null : (e) => { e.stopPropagation(); onclick(); } });
}
function select(options, value, onchange, off, cls, clearable) {
  const s = h('select', { class: 'field' + (cls ? ' ' + cls : ''), disabled: !!off, onchange: e => { const v = e.target.value; e.target.blur(); onchange(v); } });
  /* Nothing chosen yet: say so, so no item looks chosen. A clearable menu keeps "Not chosen" as a choice. */
  if (!value || clearable) s.appendChild(h('option', { value: '', selected: !value, disabled: !clearable, text: 'Not chosen' }));
  for (const o of options) s.appendChild(h('option', { value: o, selected: o === value, text: o }));
  if (value && !options.includes(value)) s.appendChild(h('option', { value, selected: true, text: value }));
  return s;
}
/* A folder path that wraps after a backslash, not inside a folder name (a name wider than the box still wraps). */
function pathText(p) {
  const parts = String(p).split('\\');
  return parts.map((part, i) => i < parts.length - 1 ? [part + '\\', h('wbr')] : part);
}
function input(value, onchange, props) {
  return h('input', Object.assign({ class: 'field', value: value == null ? '' : value, 'data-v0': value == null ? '' : String(value),
    onchange: e => onchange(e.target.value), onkeydown: e => { if (e.key === 'Enter') e.target.blur(); } }, props || {}));
}

/* ---------- formatting ---------- */
function clock(sec) {
  if (typeof sec !== 'number' || !isFinite(sec)) return sec == null ? '' : String(sec);
  const m = Math.floor(sec / 60), s = sec - m * 60;
  return String(m).padStart(2, '0') + ':' + (s < 10 ? '0' : '') + s.toFixed(1);
}
function parseClock(v) {
  const s = String(v).trim(); const m = s.match(/^(\d+):(\d+(?:\.\d+)?)$/);
  if (m) return +m[1] * 60 + +m[2];
  const n = parseFloat(s); return isFinite(n) ? n : s;
}
const secs = v => typeof v === 'number' ? (Math.round(v * 10) / 10) + ' s' : (v == null ? '' : String(v));

/* ---------- drawn stand-in pictures (numbers only, no state text) ---------- */
const LOOKS = [['#6f9fd8','#cfe2f0','#2d6b78','#163541','#3f5a45'],['#4f78b8','#f2c99a','#2a5f76','#10303f','#4a5238'],
 ['#8fb7dd','#e7eef2','#3a7d86','#1c4650','#56704a'],['#5b4f86','#eaa06a','#38486e','#171d36','#3a3140'],
 ['#79aeca','#d9ead9','#4f7a52','#233f2a','#6a7f45'],['#3f5f9a','#e8b27c','#41603f','#1b2c22','#5a4a35'],
 ['#31416e','#d9825f','#2b3a5c','#10172b','#33283a']];
let gid = 0;
function scene(n, vb) {
  n = (Math.abs(n | 0) % 7) + 1; const [a, b, c, d, e] = LOOKS[n - 1], x = (n * 23) % 70, g = 'g' + (++gid);
  const box = vb || '0 0 160 90';
  const wrap = document.createElement('div'); wrap.style.cssText = 'width:100%;height:100%';
  wrap.innerHTML = `<svg viewBox="${box}" width="100%" height="100%" preserveAspectRatio="xMidYMid slice" style="display:block">
 <defs><linearGradient id="${g}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs>
 <rect x="-40" y="-40" width="240" height="170" fill="url(#${g})"/><circle cx="${40 + x}" cy="26" r="6" fill="#fff4d6" opacity=".9"/>
 <rect x="-40" y="45" width="240" height="90" fill="${c}"/>
 <path d="M-40 ${52 + n % 3 * 3} Q40 ${48 + n % 4 * 2} 75 60 T200 ${55 + n % 5} V130 H-40Z" fill="${d}"/>
 <path d="M${90 - n * 5} 130 L${112 - n * 3} ${50 + n % 3 * 4} Q130 ${40 + n % 4 * 3} 200 48 V130Z" fill="${e}"/>
 <path d="M10 70h22M40 78h30M18 84h14M55 66h12" stroke="#fff" stroke-width=".5" opacity=".35"/></svg>`;
  return wrap;
}
function picture(url, n) {
  if (url && !FILE) {
    const src = String(url) + (String(url).includes('?') ? '&' : '?') + 't=' + encodeURIComponent(TOKEN);
    return h('img', { src, alt: '' });
  }
  return FILE ? scene(n) : h('div', { style: 'width:100%;height:100%;background:var(--bg-field)' });
}
/* The server sends "None" for a straight cut and null after the last cut. */
function transLabel(c, last) {
  if (last || c.transition === null || c.transition === 'End') return 'End';
  if (!c.transition || c.transition === 'None' || c.transition === 'Straight cut') return 'Straight cut';
  return c.transition;
}
/* The menu shows "Straight cut"; the server is sent 'None' for it. */
const wire = v => v === 'Straight cut' ? (FILE ? v : 'None') : v;
/* Transitions whose note says they do not work are left out. */
const works = x => !(x.note && /not work|doesn.t work|does not|missing|not installed|unavailable|not available|fail/i.test(x.note));
function logoSvg() {
  const d = document.createElement('div'); d.className = 'logo';
  d.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2"><circle cx="5" cy="6" r="3"/><circle cx="19" cy="6" r="3"/><circle cx="5" cy="18" r="3"/><circle cx="19" cy="18" r="3"/><path d="M7 8l10 8M17 8L7 16"/></svg>';
  return d;
}

/* ---------- sample state for file mode ---------- */
/* The built-ins as logic/transitions.py BUILT_IN_GROUPS lists them (sample pictures only). */
const SAMPLE_BUILT_INS = [
  ['Dissolve', 'Cross Dissolve|Additive Dissolve|Non-Additive Dissolve|Dip To Color Dissolve|Blur Dissolve|Smooth Cut'],
  ['Iris', 'Arrow Iris|Cross Iris|Diamond Iris|Eye Iris|Hexagon Iris|Oval Iris|Pentagon Iris|Square Iris|Triangle Iris'],
  ['Motion', 'Barn Door|Push|Slide|Split'], ['Shape', 'Box|Heart|Star|Triangle Left|Triangle Right'],
  ['Wipe', 'Band Wipe|Center Wipe|Clock Wipe|Edge Wipe|Radial Wipe|Spiral Wipe|Venetian Blind Wipe|X Wipe'],
  ['Fusion Transitions', 'Block Glitch|Box Twist|Box Wipe|Brightness Flash|Camera Shake|Checker Wipe|Circle Spin|Circles|Crash Zoom|Cube|' +
    'Detail Dissolve|Disarrange|Drop Warp|Edgy|Elastic Rubber|Fall and Bounce|Film Strip|Flip 3D|Fold|Foreground Wipe|Glitch|Glow|' +
    'Horizon Reveal|Inverse Flash|Logo Wipe|Luma Wipe|Mosaic|Mosaic Center Wipe|Mosaic Dissolve|Mosaic Edge Wipe|Multi Circle Wipe|' +
    'Noise Dissolve|Page Curl|Paint On|Pan Down|Pan Left|Pan Right|Pan Up|Perspective|Pop Wobble|Pop Wobble Reverse|Posterize|' +
    'RGB Splitter|Radial|Ripple Warp|Rotate|Rotate 90|Round and Down|Shape Transition|Shash|Shatter|Slice Push|Slide Down|Slide Left|' +
    'Slide Right|Slide Up|Slide and Hold|Spin|Stretch Blur|Three Color Flash|Tile Wipe|Tunnel of Light|Vee Wipe|Warp|Zoom In|Zoom In and Out']];
function sample() {
  const clipNames = ['CLIP_0041.MP4','CLIP_0044.MP4','CLIP_0042.MP4','CLIP_0043.MP4','CLIP_0045.MP4','CLIP_0046.MP4','CLIP_0047.MP4','CLIP_0048.MP4','CLIP_0049.MP4','CLIP_0050.MP4','CLIP_0051.MP4','CLIP_0052.MP4'];
  const infos = ['5120 × 2880 · 25 · H.265 10-bit','5120 × 2880 · 25 · H.265 10-bit','3840 × 2160 · 50 · H.265 10-bit','3840 × 2160 · 25 · H.264 8-bit','5120 × 2880 · 25 · H.265 10-bit'];
  const durs = ['00:48','01:12','00:31','00:22','00:06','00:40','00:18','00:27','00:52','00:09','00:33','00:15'];
  const rows = [['CLIP_0041.MP4',6.2,14.5,'Cross Dissolve',10],['CLIP_0041.MP4',19.8,28.1,'Whip',16],['CLIP_0041.MP4',33.4,41.7,'Straight cut',0],
    ['CLIP_0044.MP4',8.3,16.6,'Additive Dissolve',12],['CLIP_0044.MP4',23.0,31.3,'Cross Dissolve',14],['CLIP_0044.MP4',38.5,46.8,'Dip To Color Dissolve',20],['CLIP_0044.MP4',55.2,63.5,'End',0]];
  const photoNames = Array.from({ length: 24 }, (_, i) => 'IMG_0' + (101 + i) + '.DNG');
  return {
    connected: true, busy: false, project: 'Sample Trip', timeline: 'Timeline 1', clipCount: 12, videoCount: 12, photoCount: 24,
    clips: clipNames.map((n, i) => ({ id: 'c' + i, name: n, info: infos[i % 5], duration: durs[i], seconds: parseClock(durs[i]), picked: i < 2 })),
    timing: { total: 58, cuts: 7, spare: 25 },
    transitions: { items: SAMPLE_BUILT_INS.flatMap(([section, names]) => names.split('|').map((name, i) =>
        ({ name, group: 'builtin', section, on: section === 'Dissolve' && i < 4, note: '' }))).concat(
      ['Diag Whip', 'Whip', 'Zoom', 'Companion Demo Extra Long Spiral Light Leak Wipe Transition'].map(name =>
        ({ name, group: 'pack', section: 'Demo Moves.drfx', on: name === 'Whip', note: '' }))), min: 10, max: 20 },
    export: { luts: ['Cool Look', 'Sample Log to Rec709', 'Warm Look'], lut: 'Sample Log to Rec709',
      presets: ['Sample Video', 'Sample Still', 'YouTube 1080p', 'H.265 Master'], preset: 'Sample Video', photoPreviews: true, stillPreset: 'Sample Still', folder: 'C:\\Users\\you\\Videos\\Exports' },
    finishing: { steady: true, auto_color: false, title_on: true,
      title: 'Sample Trip', available: {} },
    plan: { source: 'auto', seconds: 57.96, target: 58, over: false, selected: 1,
      choices: ['None', 'Additive Dissolve', 'Cross Dissolve', 'Diag Whip', 'Dip To Color Dissolve', 'Non-Additive Dissolve', 'Spin', 'Whip', 'Zoom'],
      cuts: rows.map((r, i) => ({ clip: r[0], start: r[1], end: r[2], length: 8.3, seconds: 8.28, transition: r[3], frames: r[4], thumb: null })) },
    talk: { alsoRender: false },
    photos: { available: true, note: '', current: 'p1', folder: 'C:\\Users\\you\\Videos\\Exports\\Pictures',
      items: photoNames.map((n, i) => ({ id: 'p' + i, name: n, thumb: null, ticked: i < 6,
        camera: 'Sample camera · ISO 200 · f/4 · 1/250s · 35mm eq.' })) },
    log: [{ time: '09:12:40', text: 'Connected to DaVinci Resolve Studio' }, { time: '09:13:02', text: 'Read 12 clips from Sample Trip' },
      { time: '09:14:05', text: '7 cuts planned, 57.96 s' }],
    job: null, result: null, firstStart: null, nameInUse: null, notice: null, drsClosing: false, waiting: false,
    blocked: null, newer: { on: true, version: null },
    version: '0.4.19' /* sample only; the real number comes from the app */
  };
}
function sampleFor(hash) {
  const s = sample();
  const tl = 'DRS Drone Edit 2026-11-29 0914';
  if (hash === 'planning') { s.busy = true; s.job = { title: 'Planning cuts', percent: 35, canStop: true,
    detail: 'Reading clip 1 of 2. Long videos can take several minutes. About 2 minutes left.' }; }
  if (hash === 'notrans') s.transitions.items.forEach(x => { x.on = false; });
  if (hash === 'busy') { s.busy = true; s.job = { title: 'Rendering your video', detail: 'step 4 of 4 · new timeline built · transitions added · finishing added', percent: 62 }; }
  if (hash === 'newproject') s.nameInUse = { name: 'Sample Trip', free: 'Sample Trip - 02' };
  if (hash === 'disconnected') { s.connected = false; s.project = null; s.timeline = null; s.clipCount = 0;
    s.log.push({ time: '09:14:05', text: 'Cannot reach DaVinci Resolve' }); }
  if (hash === 'waiting') { s.connected = false; s.waiting = true; s.project = null; s.timeline = null; s.clipCount = 0; }  if (hash === 'starting') { s.connected = false; s.drsStarting = true; s.project = null; s.timeline = null; s.clipCount = 0;
    s.notice = 'DaVinci Resolve is starting. Companion connects by itself once DRS is ready.'; }
  if (hash === 'done') s.result ={ kind: 'done', title: 'Your video is ready', text: 'on the new timeline ' + tl, path: 'C:\\Users\\you\\Videos\\Exports\\' + tl + '.mp4' };
  if (hash === 'error') s.result = { kind: 'stopped', title: 'The build stopped. Nothing was rendered.',
    text: 'The new timeline ' + tl + ' is incomplete: Resolve did not add the Whip transition after cut 2.', path: null };
  if (hash === 'firststart') s.firstStart = { folder: 'C:\\Users\\you\\Videos\\Exports' };
  if (hash === 'silent') { s.busy = true; s.job = { title: 'Photos', detail: 'Resolve has not answered for 75 seconds. It may be busy or may have stopped; the app keeps waiting and does not call it from elsewhere.', percent: null };
    s.photos.noteKind = 'error'; s.photos.note = s.job.detail; }
  if (hash === 'closing') { s.busy = true; s.drsClosing = true; s.job = { title: 'Closing DRS', detail: '', percent: null }; }
  if (hash === 'closed') { s.connected = false; s.drsClosing = true; s.project = null; s.timeline = null; s.clipCount = 0;
    s.notice = 'Companion closed DaVinci Resolve.'; s.log.push({ time: '09:15:12', text: 'Closing DaVinci Resolve.' }); }
  if (hash === 'closelate') { s.busy = true; s.job = { title: 'Closing DRS', percent: null,
    detail: 'DRS has not closed after 60 seconds. It may be showing its own message; answer it in DRS. Close Companion still works.' }; }
  if (hash === 'long') { const k = 92 / 57.96; s.timing.total = 90; s.plan.target = 90; s.plan.seconds = 92; s.plan.over = true;
    s.plan.cuts.forEach(c => { c.seconds = Math.round(c.seconds * k * 100) / 100; c.length = c.seconds; }); }
  if (hash === 'notice') s.notice = 'DaVinci Resolve is running but does not answer. Check that External scripting is set to Local. ' +
    'DRS was opened again while Companion stayed open and is not answering it. Close DRS and Companion, then start Companion and press Launch DRS.';
  if (hash === 'projects') s.projects = { version: 1, folder: '', open: 'Sample Trip', openSaved: true,
    names: ['Beach Day', 'Mountain Walk', 'Old Test', 'Sample Trip'] };
  if (hash === 'blocked' || hash === 'blockedunread') { s.connected = false; s.project = null; s.timeline = null; s.clipCount = 0;
    s.blocked = hash === 'blocked' ? { needed: 'DaVinci Resolve Studio 21.2 or newer', have: 'DaVinci Resolve 20.2.1 (the free version, not Studio)', unread: false }
      : { needed: 'DaVinci Resolve Studio 21.2 or newer', have: 'DRS did not say which version it is, or whether it is Studio (it may have crashed or not be answering)', unread: true };
    s.log.push({ time: '09:12:41', text: 'Companion cannot be used with this DRS: it needs DaVinci Resolve Studio 21.2 or newer. You have: ' + s.blocked.have + '.' }); }
  if (hash === 'unproven' || hash === 'unprovenstarting' || hash === 'unprovenrunning') { s.connected = false; s.project = null; s.timeline = null; s.clipCount = 0;
    s.unproven = { needed: 'DaVinci Resolve Studio 21.2 or newer', running: hash !== 'unproven' }; s.drsStarting = hash === 'unprovenstarting';
    s.notice = hash === 'unproven' ? 'DaVinci Resolve has closed. Press Launch DRS to open it again.'
      : hash === 'unprovenrunning' ? 'DaVinci Resolve is running but does not answer. Check that External scripting is set to Local.' : ''; }
  if (hash === 'newer') s.newer.version = '0.5.0';
  if (hash === 'photosdone') s.result = { kind: 'done', title: 'Render finished', path: 'C:\\Users\\you\\Videos\\Exports\\Pictures',
    text: 'Photos exported: 6 PNG files in C:\\Users\\you\\Videos\\Exports\\Pictures from the album DRS Companion export 2026-12-03 093032.' };
  return s;
}

/* ---------- UI-only state (not sent to the server) ---------- */
const ui = {
  tab: HASH === 'talk' ? 'talk' : ['photos', 'silent', 'photosdone'].includes(HASH) ? 'photos' : 'drone',
  open: HASH === 'expanded' || HASH === 'packs' ? 'transitions' : HASH === 'timing' || HASH === 'long' ? 'timing' : null,
  clipsOpen: !['expanded', 'packs', 'timing', 'long'].includes(HASH), finishOpen: true, showLog: false,
  newProject: HASH === 'newproject', newName: '', firstFolder: null, projTicks: HASH === 'projects' ? ['Old Test'] : [], projVersion: HASH === 'projects' ? 1 : null,
  photo: { filter: 'all' }, stopped: HASH === 'stopped' || HASH === 'rescued', forced: HASH === 'rescued', help: HASH === 'help'
};

let state = FILE ? sampleFor(HASH) : null;
let lastJson = '';
let pending = false;
let pollTimer = 0;

/* ---------- server calls ---------- */
async function act(name, args) {
  if (FILE) { localAct(name, args || {}); return null; }
  let j;
  try {
    const r = await fetch('/api/action', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-DRS-Token': TOKEN },
      body: JSON.stringify({ name, args: args || {} }) });
    j = await r.json().catch(() => ({ ok: false, error: 'Bad reply from the app', down: name === 'quit' }));
    if (!j.ok && j.error && !j.down) flash(j.error);
  } catch (e) { j = { ok: false, down: true }; if (name !== 'quit') flash('The app is not answering.'); }
  if (!ui.stopped) poll();
  return j;
}
/* Values typed in the cut fields but not yet sent travel with Build. */
function typedEdits(s) {
  const p = s.plan || {}, cuts = p.cuts || [], i = p.selected, c = cuts[i], out = [];
  if (typeof i !== 'number' || !c) return out;
  const f = k => document.querySelector('input[data-f="' + k + '"]');
  const moved = el => el && el.value !== el.dataset.v0;
  const st = f('cstart'), en = f('cend'), fr = f('cframes');
  if (moved(st) || moved(en)) out.push({ name: 'trim_cut', args: { index: i,
    start: moved(st) ? String(st.value).trim() : c.start, end: moved(en) ? String(en.value).trim() : c.end } });
  if (moved(fr)) { const sel = fr.parentElement.querySelector('select');
    out.push({ name: 'set_cut_transition', args: { index: i, name: wire(sel ? sel.value : ''), frames: +fr.value } }); }
  return out;
}
function localAct(name, a) {
  const s = state;
  if (name === 'set_clip') { const c = s.clips.find(c => c.id === a.id); if (c) c.picked = a.picked; }
  else if (name === 'select_cut') s.plan.selected = a.index;
  else if (name === 'set_finishing') s.finishing[a.key] = a.value;
  else if (name === 'set_transition') { const x = s.transitions.items.find(x => x.name === a.name); if (x) x.on = a.on; }
  else if (name === 'set_source') s.plan.source = a.source;
  else if (name === 'dismiss_result') s.result = null;
  else if (name === 'set_talk') Object.assign(s.talk, a);
  else if (name === 'photo_select') s.photos.current = a.id;
  else if (name === 'photo_tick') { const p = s.photos.items.find(p => p.id === a.id); if (p) p.ticked = a.ticked; }
  else if (name === 'photo_tick_all') s.photos.items.forEach(p => p.ticked = true);
  else if (name === 'photo_invert') s.photos.items.forEach(p => p.ticked = !p.ticked);
  else if (name === 'open_guide' || name === 'open_logs' || name === 'open_newer') flash('Sample only: nothing was opened.');
  else if (name === 'set_update_check') s.newer.on = a.on;
  else if (name === 'list_projects') s.projects = sampleFor('projects').projects;
  else if (name === 'close_projects' || name === 'open_project') s.projects = null;
  else if (name === 'delete_projects' && s.projects) s.projects = Object.assign({}, s.projects,
    { version: s.projects.version + 1, names: s.projects.names.filter(n => !a.names.includes(n)) });
  render();
}
let flashMsg = null, flashTimer = 0;
function flash(msg) { flashMsg = msg; clearTimeout(flashTimer); flashTimer = setTimeout(() => { flashMsg = null; render(); }, 6000); render(); }

/* A DRS call that hangs can stall all of Companion (seen on a test PC, 2026-12-04), so the
   page itself has to notice that nothing answers; the app cannot tell it then. */
const SILENT_MS = 45000;
const SILENT_TEXT = 'No answer for 45 seconds: DRS may be busy or stuck. Look at DRS for an error box. Companion carries on by itself.';
const CRASHED_TEXT = 'DRS has crashed and its crash report window is open. Press Ignore or Send there: Companion comes back by itself, then press Launch DRS.';
let askedAt = 0, silent = false, drsBusy = false, drsCrashed = false, busyAskedAt = 0; /* askedAt: first state request still unanswered (0: none) */
function setSilent(on) { if (silent !== on) { silent = on; if (!on) drsBusy = drsCrashed = false; render(); } updateRescue(); }

/* While all of Companion is stuck, only its small helper program (rescue.py) can still act. It
   refuses while Companion answers. The card sits outside #app so no redraw rule can hide it. */
let rescue = null, rescueCard = null, rescueBusy = false;
function rescueShown() { return silent && !!rescue && !ui.stopped; }
function updateRescue() {
  if (!rescueShown()) { if (rescueCard) { rescueCard.remove(); rescueCard = null; } return; }
  askBusy();
  if (rescueCard) return;
  /* DRS's window still answers Windows: DRS is busy (for example playing a timeline), not stuck. */
  rescueCard = drsCrashed
    ? h('div', { class: 'card rescue', role: 'alertdialog', 'aria-label': 'DRS has crashed' },
      h('h2', { text: 'DRS has crashed' }),
      h('div', { class: 'mute', text: CRASHED_TEXT }),
      h('div', { class: 'row', style: 'margin-top:14px;justify-content:flex-end' }, btn('Close Companion', forceClose)),
      h('div', { class: 'rescuesay', 'aria-live': 'polite' }))
    : drsBusy
    ? h('div', { class: 'card rescue', role: 'alertdialog', 'aria-label': 'DRS is busy' },
      h('h2', { text: 'DRS is busy' }),
      h('div', { class: 'mute', text: BUSY_TEXT }),
      h('div', { class: 'row', style: 'margin-top:14px;justify-content:flex-end' }, btn('Close Companion', forceClose)),
      h('div', { class: 'rescuesay', 'aria-live': 'polite' }))
    : h('div', { class: 'card rescue', role: 'alertdialog', 'aria-label': 'Companion is not answering' },
    h('h2', { text: 'Companion is not answering' }),
    h('div', { class: 'mute', text: 'DRS may be busy or stuck. You can wait, or use one of these.' }),
    h('div', { class: 'small', text: 'End DRS: unsaved work in DRS is lost; Companion comes back by itself. Close Companion: DRS is left as it is.' }),
    h('div', { class: 'row', style: 'margin-top:14px;justify-content:flex-end' }, btn('End DRS', endDrs), btn('Close Companion', forceClose)),
    h('div', { class: 'rescuesay', 'aria-live': 'polite' }));
  document.body.appendChild(rescueCard);
  placeRescue();
}
/* The card sits just under the tab row, however many lines the header has wrapped to; in a short
   window it moves up as far as it must and scrolls inside. */
function placeRescue() {
  if (!rescueCard) return;
  const row = app.querySelector('.tabrow');
  const room = window.innerHeight - 8;
  rescueCard.style.maxHeight = 'none';
  let top = row ? row.getBoundingClientRect().bottom + 8 : 118;
  if (top + rescueCard.offsetHeight > room) top = Math.max(8, room - rescueCard.offsetHeight);
  rescueCard.style.top = top + 'px';
  rescueCard.style.maxHeight = (room - top) + 'px';
}
window.addEventListener('resize', placeRescue);
const BUSY_TEXT = 'DaVinci Resolve is busy (for example playing a timeline) and is not answering Companion yet. Wait, or pause playback in DRS: Companion comes back by itself.';
/* Ask the helper (it keeps running) whether DRS's window answers; at most every 3 seconds. */
async function askBusy() {
  if (FILE || !rescue || Date.now() - busyAskedAt < 3000) return;
  busyAskedAt = Date.now();
  let busy = false, crashed = false;
  try {
    const r = await fetch('http://127.0.0.1:' + rescue.port + '/', { method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'text/plain' }, body: JSON.stringify({ token: rescue.token, do: 'drs_window' }) });
    const j = await r.json();
    busy = !!(j && j.busy === true);
    crashed = !!(j && j.crashed === true);
  } catch (e) { busy = crashed = false; }
  if ((busy !== drsBusy || crashed !== drsCrashed) && silent) {
    drsBusy = busy;
    drsCrashed = crashed;
    if (rescueCard) { rescueCard.remove(); rescueCard = null; }
    updateRescue(); render();
  }
}
function rescueSay(text) { if (rescueCard) rescueCard.querySelector('.rescuesay').textContent = text || ''; }
async function rescueAct(what) {
  if (rescueBusy || !rescue) return null;
  rescueBusy = true;
  if (rescueCard) rescueCard.querySelectorAll('button').forEach(b => { b.disabled = true; });
  let j;
  if (FILE) j = { ok: false, text: 'Sample only: nothing was done.' };
  else {
    try {
      const r = await fetch('http://127.0.0.1:' + rescue.port + '/', { method: 'POST', cache: 'no-store',
        headers: { 'Content-Type': 'text/plain' }, body: JSON.stringify({ token: rescue.token, do: what }) });
      j = await r.json();
    } catch (e) { j = null; }
    if (!j || typeof j.text !== 'string') j = { ok: false, down: true, text: 'No answer came back, so it is not known whether that worked.' };
  }
  rescueBusy = false;
  if (rescueCard) rescueCard.querySelectorAll('button').forEach(b => { b.disabled = false; });
  return j;
}
function endDrs() {
  if (!window.confirm('End DRS now? DRS may only be busy. Any work in DRS that is not saved will be lost. ' +
    'Afterwards Companion comes back by itself; then press Launch DRS.')) return;
  rescueSay('Ending DRS…');
  rescueAct('end_drs').then(j => { if (j) rescueSay(j.text); });
}
/* Close Companion does not ask: DRS is left running, so its work can still be saved. */
async function forceClose() {
  rescueSay('Closing Companion…');
  const j = await rescueAct('close_companion');
  if (!j) return;
  if (j.down) { /* the helper may be gone with Companion: ask Companion itself, as before */
    rescueSay(j.text);
    const q = await act('quit');
    if (!q || !(q.ok || q.down)) return;
    ui.gone = !!q.down;
  } else if (!j.ok) { rescueSay(j.text); return; }
  else ui.forced = true;
  ui.stopped = true; clearInterval(pollTimer); updateRescue();
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  render();
  try { window.close(); } catch (e) { /* the words on screen stand */ }
}

async function poll() {
  if (FILE || ui.stopped) return;
  if (!askedAt) askedAt = Date.now();
  else if (Date.now() - askedAt >= SILENT_MS) setSilent(true);
  try {
    const r = await fetch('/api/state', { headers: { 'X-DRS-Token': TOKEN }, cache: 'no-store' });
    if (!r.ok) throw new Error(r.status);
    const txt = await r.text();
    askedAt = 0;
    setSilent(false);
    if (txt !== lastJson) { lastJson = txt; state = JSON.parse(txt); render(); }
    rescue = (state && state.rescue) || null;
  } catch (e) {
    if (!state) { state = { connected: false, waiting: true, log: [], notice: 'Waiting for the app…' }; render(); }
  }
}

/* Re-drawing while someone types would lose their text, so wait until they leave the field. */
function editing() {
  const a = document.activeElement;
  return a && app.contains(a) && (a.tagName === 'INPUT' || a.tagName === 'SELECT' || a.tagName === 'TEXTAREA') && a.type !== 'range';
}
document.addEventListener('focusout', () => setTimeout(() => { if (pending && !editing()) render(); }, 0));

function render() {
  if (!state) return;
  if (editing()) { pending = true; return; }
  pending = false;
  const scrolls = {};
  /* Every box that scrolls has a data-k name, so a redraw (every state change) keeps its place. */
  app.querySelectorAll('[data-k]').forEach(e => { scrolls[e.dataset.k] = [e.scrollTop, e.scrollLeft]; });
  const focusKey = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.f : null;
  app.replaceChildren(...view(state));
  app.querySelectorAll('[data-k]').forEach(e => { const was = scrolls[e.dataset.k]; if (was) { e.scrollTop = was[0]; e.scrollLeft = was[1]; } });
  if (focusKey) { const f = app.querySelector('[data-f="' + CSS.escape(focusKey) + '"]'); if (f) f.focus(); }
  placeLog();
  placeRescue();
}
/* The activity list opens just above the bottom bar, however many lines the bar has wrapped to. */
function placeLog() {
  const panel = app.querySelector('.logpanel'), bar = app.querySelector('.bar');
  if (!panel || !bar) return;
  panel.style.bottom = (app.clientHeight - bar.offsetTop + 8) + 'px';
  panel.style.maxHeight = Math.max(80, Math.min(260, bar.offsetTop - 24)) + 'px';
}
window.addEventListener('resize', placeLog);

/* ---------- views ---------- */
function view(s) {
  const out = [];
  if (ui.stopped) { app.classList.add('center'); out.push(stoppedView()); return out; }
  if (s.firstStart) { app.classList.add('center'); out.push(firstStart(s)); return out; }
  app.classList.remove('center');
  out.push(topBar(s));
  const tabsOff = !s.connected;
  out.push(h('div', { class: 'row tabrow' }, h('div', { class: 'tabs' + (tabsOff ? ' off' : ''), role: 'tablist' },
    [['drone', 'Drone editor'], ['talk', 'Still photo'], ['photos', 'Photos']].map(([k, label]) =>
      h('button', { class: 'tab' + (ui.tab === k ? ' on' : ''), type: 'button', role: 'tab', disabled: tabsOff,
        onclick: () => { ui.tab = k; ui.showLog = false; render(); } }, label))), topNote(s)));
  if (s.blocked) out.push(blockedCard(s));
  else if (s.unproven && !s.connected) out.push(unprovenCard(s));
  else if (!s.connected) out.push(disconnected(s));
  else if (ui.tab === 'talk') out.push(talk(s));
  else if (ui.tab === 'photos') out.push(photos(s));
  else out.push(drone(s));
  out.push(bottomBar(s));
  if (ui.showLog) out.push(h('div', { class: 'logpanel', 'data-k': 'log' },
    (s.log || []).slice().reverse().map(l => h('div', { class: 'logline' }, h('span', { class: 't', text: l.time }), t('  ' + (l.text || ''))))));
  if (ui.newProject || (s.nameInUse && JSON.stringify(s.nameInUse) !== ui.dismissedNiu)) out.push(newProject(s));
  else if (s.projects) out.push(projectsDialog(s));
  else if (ui.help) out.push(helpDialog(s));
  return out;
}

function topBar(s) {
  /* A DRS that does not qualify: only Refresh (check again) and Close Companion work. */
  const busy = !!s.busy, off = !s.connected || busy || !!s.blocked;
  const n = (k, one) => (s[k] || 0) + ' ' + one + ((s[k] || 0) === 1 ? '' : 's');
  /* The project line sits under the name, so the buttons keep their room at 1280 wide. */
  const ctx = s.connected && s.project
    ? h('div', { class: 'mute ctx', title: s.project + ' · ' + (s.timeline || 'No timeline') }, 'Project ', h('b', { text: s.project }), t('  ·  ' + (s.timeline || 'No timeline') + '  ·  ' + n('videoCount', 'video') + ' · ' + n('photoCount', 'photo')))
    : h('div', { class: 'mute ctx', text: 'No project open' });
  /* Close DRS while connected. Launch DRS is only on the not-connected card (one button, none
     while DRS starts). */
  const drsSlot = s.connected ? btn('Close DRS', closeDrs, '', busy) : null;
  const ver = s.version ? h('span', { class: 'ver', text: 'Version ' + s.version }) : null;
  /* A newer Companion is out (only said; nothing is downloaded). The link is a fixed address in the app. */
  const up = s.newer || {};
  const newerNote = up.on && up.version ? h('button', { class: 'newer', type: 'button', title: 'Opens the DRS Companion download page in your web browser',
    onclick: () => act('open_newer') }, 'Version ' + up.version + ' is out: see what is new') : null;
  /* In a narrow window the buttons move to their own line and wrap there (Close Companion stays in
     view); the name, version, notice and project line wrap rather than end in "…". */
  return h('div', { class: 'row topbar' }, logoSvg(), h('div', { class: 'brand' }, h('div', { class: 'name' }, 'DRS Companion', ver, newerNote), ctx),
    silent ? h('span', { class: 'pill warnp' }, drsCrashed ? '● DRS crashed' : drsBusy ? '● DRS busy' : '● Not responding')
      : s.blocked ? h('span', { class: 'pill badp' }, '● DRS not supported')
      : s.unproven && !s.connected ? h('span', { class: 'pill badp' }, '● Needs DRS Studio 21.2')
      : s.waiting ? h('span', { class: 'pill' }, '● Contacting DRS')
      : h('span', { class: 'pill ' + (s.connected ? 'ok' : 'badp') }, s.connected ? '● Connected' : '● Disconnected'),
    h('div', { class: 'topbtns' },
      btn('Refresh', () => act('refresh'), '', busy || s.waiting), drsSlot,
      btn('New project', () => { ui.newProject = true; ui.newName = ''; render(); }, '', off),
      btn('Projects', openProjects, '', off || s.drsClosing),
      btn('Import folder', () => act('import_folder'), '', off),
      btn('Help', () => { ui.help = true; render(); }, '', !!s.blocked || !!s.unproven),
      btn('Close Companion', closeCompanion, '')));
}
/* The warning sits in the tab row, whole: beside the tabs when there is room, else under them. */
function topNote(s) {
  const note = topNoteText(s);
  return note ? h('div', { class: 'notebox' }, note) : null;
}
function topNoteText(s) {
  if (silent) { const t = drsCrashed ? CRASHED_TEXT : drsBusy ? BUSY_TEXT : SILENT_TEXT; return h('span', { class: 'pill warnp topnote', title: t, text: t }); }
  return flashMsg ? h('span', { class: 'pill badp topnote', title: flashMsg, text: flashMsg })
    : (s.notice ? h('span', { class: 'pill warnp topnote', title: s.notice, text: s.notice }) : null);
}
/* Close DRS asks first; the page's own box cannot be skipped by a stray click. */
function closeDrs() {
  const s = state || {};
  let ask = 'Close DaVinci Resolve Studio? Companion saves the open project first, then closes DRS.';
  if (s.plan && (s.plan.cuts || []).length) ask += " Companion's picks and cut list are cleared; your choices stay.";
  if (window.confirm(ask)) act('close_resolve');
}
/* Close Companion: the app stops at once unless Resolve is still working (then it says why). */
async function closeCompanion() {
  if (FILE) { ui.stopped = true; render(); return; }
  if (rescueShown()) { forceClose(); return; } /* Companion is stuck: its helper closes it */
  const j = await act('quit'); /* a refusal is shown by act() */
  if (!j || !(j.ok || j.down)) return; /* down: it stopped before it could answer */
  ui.stopped = true; clearInterval(pollTimer); render();
  try { window.close(); } catch (e) { /* Companion closes this window itself */ }
}
function stoppedView() {
  if (ui.gone) return h('div', { class: 'card panel firstpanel', 'data-k': 'card-gone' },
    h('div', { class: 'row' }, logoSvg(), h('div', { class: 'name' }, 'Companion has stopped')),
    h('div', { class: 'mute', style: 'margin-top:14px' }, 'Companion is not running any more. You can close this window.'));
  if (ui.forced) return h('div', { class: 'card panel firstpanel', 'data-k': 'card-forced' },
    h('div', { class: 'row' }, logoSvg(), h('div', { class: 'name' }, 'Companion was closed')),
    h('div', { class: 'mute', style: 'margin-top:14px' }, 'Companion was closed while it was not answering. DRS was left as it was. You can close this window.'));
  return h('div', { class: 'card panel firstpanel', 'data-k': 'card-stopped' },
    h('div', { class: 'row' }, logoSvg(), h('div', { class: 'name' }, 'Companion has stopped')),
    h('div', { class: 'mute', style: 'margin-top:14px' }, 'Your settings are saved. You can close this window.'));
}

function disconnected(s) {
  /* No connect has answered yet: nothing is known about DRS, so nothing is said against it. */
  if (s.waiting) return h('div', { class: 'main center' }, h('div', { class: 'card panel', 'data-k': 'card-waiting', style: 'width:620px' },
    h('h2', { text: 'Contacting DaVinci Resolve' }),
    h('div', { style: 'margin-top:14px;font-size:14px', text: 'Companion is asking DRS whether it is open. This usually takes a few seconds; there is nothing to press.' }),
    h('div', { class: 'mute', style: 'margin-top:16px' }, 'If DRS does not answer, Companion says so after 45 seconds.')));
  if (s.leftover) return leftoverCard(s);
  if (s.drsStarting) return h('div', { class: 'main center' }, h('div', { class: 'card panel', 'data-k': 'card-starting', style: 'width:620px' },
    h('h2', { text: 'DaVinci Resolve is starting' }),
    h('div', { style: 'margin-top:14px;font-size:14px', text: 'Companion connects by itself once DRS is ready, usually within a minute. There is nothing to press.' }),
    h('div', { class: 'mute', style: 'margin-top:16px' }, 'Companion does not contact DRS while it starts, so the start is not disturbed.')));
  return h('div', { class: 'main center' }, h('div', { class: 'card panel', 'data-k': 'card-disconnected', style: 'width:620px' },
    h('h2', { text: 'Cannot reach DaVinci Resolve' }),
    h('div', { class: 'badline', text: 'Resolve not running or Studio external scripting disabled' }),
    h('div', { class: 'col', style: 'gap:12px;margin-top:18px;font-size:14px' },
      h('div', {}, h('span', { class: 'step' }, '1'), 'If Resolve is closed, press ', h('b', {}, 'Launch DRS')),
      h('div', {}, h('span', { class: 'step' }, '2'), 'In Resolve, open ', h('b', {}, 'Preferences > System > General')),
      h('div', {}, h('span', { class: 'step' }, '3'), 'Set ', h('b', {}, 'External scripting using: Local')),
      h('div', {}, h('span', { class: 'step' }, '4'), 'Press ', h('b', {}, 'Save'), ', then press ', h('b', {}, 'Try again'), ' here')),
    h('div', { class: 'mute', style: 'margin-top:16px' }, "You switch this on yourself. The app does not change Resolve's settings."),
    h('div', { class: 'row', style: 'justify-content:flex-end;margin-top:20px' },
      btn('Try again', () => act('refresh'), '', s.busy), btn('Launch DRS', () => act('launch_resolve'), 'pri', s.busy || s.drsClosing))));
}

/* 0.4.17: a hidden render copy of DRS left from before may still be writing a video, so Companion does not
   end it on its own. "running": DRS waits on it (Yes lets Companion end it; DRS is not started again).
   "launch": Launch DRS was refused (Yes ends it and starts DRS). Only Yes to the question ends it. */
const LEFTOVER_ASK = 'End it anyway? The video it is writing may be unfinished.';
function leftoverCard(s) {
  const running = (s.leftover || {}).case === 'running', off = s.busy || s.drsClosing;
  const endIt = () => {
    if (!window.confirm(LEFTOVER_ASK)) return;
    if (running) act('end_leftover'); else act('launch_resolve', { confirm: true });
  };
  return h('div', { class: 'main center' }, h('div', { class: 'card panel', 'data-k': 'card-leftover', role: 'alert', style: 'width:620px' },
    h('h2', { text: 'DRS may still be writing a video' }),
    h('div', { style: 'margin-top:14px;font-size:14px', text: running
      ? 'A hidden render copy of DRS left from before may still be writing a video. While it is there DRS does not answer Companion, so Companion waits and carries on by itself once it has finished.'
      : 'A hidden render copy of DRS left from before may still be writing a video. With it there a new DRS would not answer, so DRS was not started. Wait for it to finish, then press Launch DRS again.' }),
    h('div', { class: 'mute', style: 'margin-top:16px' }, 'If it never finishes, you can end it. The video it is writing may then be unfinished.'),
    h('div', { class: 'row', style: 'justify-content:flex-end;margin-top:20px' },
      running ? null : btn('Launch DRS', () => act('launch_resolve'), '', off),
      btn('End it anyway', endIt, 'pri', off))));
}

/* DRS answered but is not DaVinci Resolve Studio 21.2 or newer (or would not say). Companion refuses
   everything else too; only Try again and Close Companion work. It clears by itself. */
function blockedCard(s) {
  const b = s.blocked || {};
  return h('div', { class: 'main center' }, h('div', { class: 'card panel', 'data-k': 'card-blocked', role: 'alert', style: 'width:620px' },
    h('h2', { text: 'Companion cannot be used with this DaVinci Resolve' }),
    h('div', { class: 'col', style: 'gap:10px;margin-top:16px;font-size:14px' },
      h('div', {}, h('span', { class: 'mute' }, 'Needed: '), h('b', { text: b.needed || '' })),
      h('div', {}, h('span', { class: 'mute' }, 'You have: '), h('b', { text: b.have || '' }))),
    h('div', { style: 'margin-top:16px;font-size:14px', text: b.unread
      ? 'DRS may have crashed or not be answering. Look at DRS for an error box. If DRS does not respond, close it (if it will not close, end DaVinci Resolve in Task Manager). Companion then shows Launch DRS to open it again. Companion keeps checking by itself and carries on as soon as DRS answers clearly.'
      : 'Install DaVinci Resolve Studio 21.2 or newer and open it. Companion notices by itself, or press Try again.' }),
    h('div', { class: 'mute', style: 'margin-top:12px', text: 'Companion read only the name and version of DRS. Nothing in DRS was changed.' }),
    h('div', { class: 'row', style: 'justify-content:flex-end;margin-top:20px' },
      btn('Try again', () => act('refresh'), '', s.busy), btn('Close Companion', closeCompanion, 'pri'))));
}

/* After a DRS that did not qualify: until one that qualifies answers, Companion refuses everything but
   Try again, Close Companion and (once DRS has closed) Launch DRS. Three cases: DRS has closed (offer
   Launch DRS), DRS is starting (wait), DRS runs but does not answer (the scripting steps; Launch DRS
   would be refused while it runs, so it is not offered). */
function unprovenCard(s) {
  const u = s.unproven || {}, need = u.needed || '';
  const offerLaunch = !s.drsStarting && !u.running;
  const steps = !s.drsStarting && u.running;
  return h('div', { class: 'main center' }, h('div', { class: 'card panel', 'data-k': 'card-unproven', role: 'alert', style: 'width:620px' },
    h('h2', { text: 'Waiting for ' + need }),
    h('div', { style: 'margin-top:16px;font-size:14px', text: s.drsStarting
      ? 'DaVinci Resolve is starting. Companion checks its version once it is ready and carries on by itself if it is ' + need + '.'
      : steps ? 'DaVinci Resolve is running but is not answering Companion, so Companion cannot check its version yet.'
      : 'The last DaVinci Resolve that Companion saw was not ' + need + '. Open one that is with Launch DRS: Companion checks its version and carries on by itself.' }),
    steps ? h('div', { class: 'col', style: 'gap:12px;margin-top:16px;font-size:14px' },
      h('div', {}, h('span', { class: 'step' }, '1'), 'In Resolve, open ', h('b', {}, 'Preferences > System > General')),
      h('div', {}, h('span', { class: 'step' }, '2'), 'Set ', h('b', {}, 'External scripting using: Local')),
      h('div', {}, h('span', { class: 'step' }, '3'), 'Press ', h('b', {}, 'Save'), ', then press ', h('b', {}, 'Try again'), ' here'),
      h('div', { class: 'mute' }, 'If DRS is not responding, close it (if it will not close, end DaVinci Resolve in Task Manager). Companion then shows Launch DRS.')) : null,
    h('div', { class: 'mute', style: 'margin-top:12px', text: offerLaunch
      ? 'Until then only Launch DRS, Try again and Close Companion work.'
      : 'Until then only Try again and Close Companion work.' }),
    h('div', { class: 'row', style: 'justify-content:flex-end;margin-top:20px' },
      btn('Try again', () => act('refresh'), '', s.busy),
      offerLaunch ? btn('Launch DRS', () => act('launch_resolve'), 'pri', s.busy || s.drsClosing) : null,
      btn('Close Companion', closeCompanion, offerLaunch ? '' : 'pri'))));
}

/* ----- Drone editor ----- */
function accordion(key, title, summary, body) {
  const open = ui.open === key;
  return h('div', { class: 'card' },
    h('div', { class: 'head click', onclick: () => { ui.open = open ? null : key; render(); } },
      h('span', { class: 'chev', text: open ? '▾' : '▸' }), h('b', { text: title }), h('span', { class: 'sum', text: summary })),
    open ? body() : null);
}
function finishAvail(s, key) {
  const a = s.finishing && s.finishing.available;
  if (a === false) return false;
  if (Array.isArray(a)) return a.includes(key);
  if (a && typeof a === 'object' && key in a) return !!a[key];
  return true;
}
function drone(s) {
  const busy = !!s.busy, tm = s.timing || {}, tr = s.transitions || { items: [] }, ex = s.export || {}, fin = s.finishing || {};
  const clips = s.clips || [], picked = clips.filter(c => c.picked).length;
  /* Full length of the ticked clips, whole seconds: "2 of 5 picked · 18 s". */
  const pickedSecs = clips.filter(c => c.picked).reduce((n, c) => n + (+c.seconds || 0), 0);
  const pickSum = picked + ' of ' + clips.length + ' picked' + (picked ? ' · ' + Math.round(pickedSecs) + ' s' : '');
  const usable = tr.items.filter(works);
  const builtin = usable.filter(x => x.group !== 'pack'), pack = usable.filter(x => x.group === 'pack');
  const nOnB = builtin.filter(x => x.on).length, packOn = pack.filter(x => x.on).map(x => x.name);
  const trSum = nOnB ? nOnB + ' built-in' + (packOn.length ? ' + ' + packOn.join(', ') : '')
    : (packOn.length ? packOn.join(', ') : 'None selected');
  const clipCard = h('div', { class: 'card' },
    h('div', { class: 'head' }, h('span', { class: 'chev click', style: 'cursor:pointer', onclick: () => { ui.clipsOpen = !ui.clipsOpen; render(); }, text: ui.clipsOpen ? '▾' : '▸' }),
      h('b', {}, 'Clips'), h('span', { class: 'sum', text: pickSum }), btn('Auto-pick top 2', () => act('auto_pick'), 'mini', busy || !clips.length)),
    ui.clipsOpen ? h('div', { class: 'cliplist', 'data-k': 'clips' }, clips.length ? clips.map((c, i) =>
      h('div', { class: 'clip' + (c.picked ? ' sel' : '') + (busy ? ' off' : ''), onclick: () => act('set_clip', { id: c.id, picked: !c.picked }) },
        box(c.picked, () => act('set_clip', { id: c.id, picked: !c.picked }), busy),
        /* A small picture made by DRS; a plain box of the same size until it comes (rows never jump). */
        h('div', { class: 'cthumb' }, picture(c.thumb, i + 1)),
        h('div', { class: 'ci' }, h('span', { class: 'n', title: c.name, text: c.name }),
          h('span', { class: 'm', text: [c.info, c.duration].filter(Boolean).join(' · ') })))) : h('div', { class: 'small', style: 'padding:6px', text: 'No clips yet. Use Import folder.' })) : null);
  const slider = (label, key, min, max, unit) => h('div', { class: 'slider', style: 'margin-top:8px' },
    h('div', { class: 'split' }, h('span', { text: label }), h('b', { text: (tm[key] ?? '') + (unit || '') })),
    h('input', { type: 'range', min, max, step: 1, value: tm[key] ?? min, disabled: busy, 'data-f': 'range-' + key,
      onchange: e => act('set_timing', Object.assign({ total: tm.total, cuts: tm.cuts, spare: tm.spare }, { [key]: +e.target.value })) }));
  /* Total length is typed: any whole number of seconds from 1 to 3600. */
  const totalBox = h('div', { class: 'row', style: 'margin-top:8px' }, h('span', { class: 'grow', text: 'Total length (seconds)' }),
    input(tm.total, v => act('set_timing', { total: +v, cuts: tm.cuts, spare: tm.spare }),
      { class: 'field num wide', type: 'number', min: MIN_TARGET, max: MAX_TARGET, step: 1, 'data-f': 'total', disabled: busy }));
  const timing = accordion('timing', 'Timing', `${tm.total ?? '–'} s · ${tm.cuts ?? '–'} cuts · ${tm.spare ?? '–'} spare frames`, () => h('div', { class: 'opt' },
    totalBox, slider('Automatic cuts', 'cuts', 1, 20), slider('Spare frames each side', 'spare', 25, 100)));
  /* One column; a long name ends in "…" and shows whole on hover. */
  const trBox = x => h('label', { title: x.note ? x.name + ' · ' + x.note : x.name },
    box(x.on, () => act('set_transition', { name: x.name, on: !x.on }), busy), h('span', { class: 'tn', text: x.name }));
  /* Items keep their order; each new section gets its heading. */
  const sections = list => { const out = [], at = {};
    list.forEach(x => { const k = x.section || ''; if (!(k in at)) { at[k] = out.length; out.push([k, []]); } out[at[k]][1].push(x); });
    return out.map(([k, xs]) => h('div', { class: 'tgroup' }, k ? h('div', { class: 'section', text: k }) : null, h('div', { class: 'checks' }, xs.map(trBox)))); };
  const transitions = accordion('transitions', 'Transitions for Plan cuts', trSum, () => h('div', {},
    h('div', { class: 'small', style: 'margin-top:6px', text: 'Used when you press Plan cuts.' }),
    h('div', { class: 'opt' }, sections(builtin)),
    pack.length ? h('div', { class: 'opt' }, h('div', { class: 'lbl', style: 'margin-bottom:6px' }, 'More transitions (installed packs)'), sections(pack)) : null,
    h('div', { class: 'opt' }, h('div', {}, 'Length in frames'),
      h('div', { class: 'row', style: 'margin-top:6px' }, h('span', { class: 'mute' }, 'Shortest'),
        input(tr.min, v => act('set_transition_range', { min: +v, max: tr.max }), { class: 'field num', type: 'number', min: 1, 'data-f': 'trmin', disabled: busy }),
        h('span', { class: 'mute', style: 'margin-left:8px' }, 'Longest'),
        input(tr.max, v => act('set_transition_range', { min: tr.min, max: +v }), { class: 'field num', type: 'number', min: 1, 'data-f': 'trmax', disabled: busy })))));
  const color = accordion('color', 'Color and export', ex.preset || 'No render preset chosen', () => h('div', { class: 'opt' },
    /* The color file is optional: None builds with no color file applied. */
    h('div', { class: 'lbl' }, 'Color file (LUT)'), select([NO_LUT].concat(ex.luts || []), ex.lut || NO_LUT, v => act('set_lut', { lut: v === NO_LUT ? '' : v }), busy),
    h('div', { class: 'lbl', style: 'margin-top:8px' }, 'Render preset'), select(ex.presets || [], ex.preset, v => act('set_preset', { preset: v }), busy, '', true),
    h('div', { class: 'lbl', style: 'margin-top:8px' }, 'Export folder'),
    h('div', { class: 'row', style: 'gap:8px' }, h('div', { class: 'field grow', title: ex.folder || '' }, ex.folder ? pathText(ex.folder) : 'Not chosen'), btn('Browse', () => act('browse_export_folder'), 'mini', busy))));
  const finRow = (key, label, extra, note) => {
    if (!finishAvail(s, key)) return null; /* switched-off features are not shown at all */
    return h('div', { class: 'opt' }, h('div', { class: 'row' }, sw(!!fin[key], () => act('set_finishing', { key, value: !fin[key] }), busy),
      h('span', { class: 'grow', text: label })),
      note ? h('div', { class: 'small indent', style: 'margin-top:2px', text: note }) : null,
      extra && fin[key] ? extra : null);
  };
  const anyFin = ['steady', 'auto_color', 'title_on'].some(k => finishAvail(s, k));
  const finCard = h('div', { class: 'card' },
    h('div', { class: 'head click', onclick: () => { ui.finishOpen = !ui.finishOpen; render(); } }, h('span', { class: 'chev', text: ui.finishOpen ? '▾' : '▸' }), h('b', {}, 'Finishing'), h('span', { class: 'sum' }, 'added to the new timeline')),
    ui.finishOpen ? [
      finRow('steady', 'Steadier shots'), finRow('auto_color', 'Automatic color balance'),
      finRow('title_on', 'Opening title', h('div', { class: 'indent' }, input(fin.title, v => act('set_finishing', { key: 'title', value: v }), { 'data-f': 'title', disabled: busy, maxlength: 120 })))] : null);
  const side = h('div', { class: 'col side', 'data-k': 'side' }, clipCard, timing, transitions, color, anyFin ? finCard : null);
  return h('div', { class: 'main' }, side, h('div', { class: 'col grow', 'data-k': 'droneright' }, inspector(s), reelStrip(s), cutTable(s)));
}
function inspector(s) {
  const p = s.plan || {}, cuts = p.cuts || [], busy = !!s.busy;
  const i = typeof p.selected === 'number' && cuts[p.selected] ? p.selected : -1, c = cuts[i];
  /* Every working transition, ticked or not, from plan.choices ("None" is a straight cut). */
  const choices = Array.isArray(p.choices) && p.choices.length ? p.choices.map(x => x === 'None' ? 'Straight cut' : x)
    : ['Straight cut'].concat(((s.transitions || {}).items || []).filter(x => x.on && works(x)).map(x => x.name));
  if (!c) return h('div', { class: 'card row insp', style: 'gap:16px;min-height:150px' }, h('div', { class: 'pic', style: 'width:220px;height:124px' }),
    h('div', { class: 'mute' }, cuts.length ? 'Click a cut to see it large.' : 'No cuts yet. Pick clips, then press Plan cuts.'));
  const last = i === cuts.length - 1, tl = transLabel(c, last);
  const straight = tl === 'Straight cut' || tl === 'End';
  const names = choices.includes(tl) || last ? choices : choices.concat([tl]); /* keep the cut's own */
  /* In a narrow window the picture shrinks and the controls move under it. */
  return h('div', { class: 'card row insp', style: 'gap:16px;align-items:stretch' },
    h('div', { class: 'pic', style: 'flex:1 1 240px;max-width:416px;aspect-ratio:16/9;align-self:flex-start;position:relative' }, picture(c.thumb, i + 1),
      h('span', { class: 'tag mono', style: 'left:8px;top:auto;bottom:8px', text: clock(c.start) + ' – ' + clock(c.end) })),
    h('div', { class: 'col grow', style: 'justify-content:space-between;gap:6px' },
      h('div', { class: 'row', style: 'align-items:flex-start' }, h('div', { class: 'grow' }, h('div', { class: 'mute' }, 'Selected cut'),
        h('div', {}, h('b', { style: 'font-size:18px;font-weight:600', text: 'Cut ' + (i + 1) + ' of ' + cuts.length }), h('span', { class: 'mute', style: 'margin-left:10px', text: c.clip }))),
        btn('Remove', () => act('remove_cut', { index: i }), '', busy)),
      h('div', { class: 'row' },
        h('div', { class: 'grow' }, h('div', { class: 'lbl' }, 'Start'), input(clock(c.start), v => act('trim_cut', { index: i, start: FILE ? parseClock(v) : String(v).trim(), end: c.end }), { class: 'field mono', 'data-f': 'cstart', disabled: busy })),
        h('div', { class: 'grow' }, h('div', { class: 'lbl' }, 'End'), input(clock(c.end), v => act('trim_cut', { index: i, start: c.start, end: FILE ? parseClock(v) : String(v).trim() }), { class: 'field mono', 'data-f': 'cend', disabled: busy })),
        h('div', { class: 'grow' }, h('div', { class: 'lbl' }, 'Length'), h('div', { class: 'field mono', text: secs(c.length ?? c.seconds) }))),
      h('div', {}, h('div', { class: 'lbl' }, "This cut's transition"),
        h('div', { class: 'row' }, select(last ? ['End'] : names, tl, v => act('set_cut_transition', { index: i, name: wire(v), frames: v === 'Straight cut' ? 0 : (c.frames || (s.transitions || {}).min || 10) }), busy || last),
          input(straight ? 0 : c.frames, v => act('set_cut_transition', { index: i, name: wire(tl), frames: +v }), { class: 'field num' + (straight ? ' off' : ''), type: 'number', min: 0, 'data-f': 'cframes', disabled: busy || straight }),
          h('span', { class: 'mute' }, 'frames'))),
      h('div', {}, h('div', { class: 'lbl' }, 'Which part of the clip is used'),
        h('div', { class: 'row wraprow' }, btn('◀ Use earlier footage', () => act('slide_cut', { index: i, direction: -1 }), 'grow', busy),
          btn('Use later footage ▶', () => act('slide_cut', { index: i, direction: 1 }), 'grow', busy)),
        h('div', { class: 'small' }, 'Slides the cut along the clip. Same length, spare frames kept.'))));
}
/* Scale labels: "45 s" under a minute, "1:30" from 60 s up. */
function tickLabel(sec) {
  const r = Math.round(sec);
  return r < 60 ? r + ' s' : Math.floor(r / 60) + ':' + String(r % 60).padStart(2, '0');
}
function reelStrip(s) {
  const p = s.plan || {}, cuts = p.cuts || [], target = p.target || 58, total = p.seconds || 0;
  const scale = Math.max(target, total) || 1; /* the strip is drawn to the larger of the two */
  const strip = h('div', { class: 'strip', id: 'cutstrip' });
  let x = 0; const colors = {}, pal = ['#2f5560', '#4b5a3a', '#4a3f63', '#5c4a30', '#2f4a66'];
  cuts.forEach((c, i) => {
    const w = Math.max(0, +(c.seconds ?? c.length) || 0) / scale * 100;
    if (!(c.clip in colors)) colors[c.clip] = pal[Object.keys(colors).length % pal.length];
    strip.appendChild(h('div', { class: 'seg', title: (c.clip || '') + ' · ' + secs(c.seconds ?? c.length),
      style: `left:calc(${x}% + 1px);width:calc(${w}% - 2px);background:${colors[c.clip]};${i === p.selected ? 'outline:2px solid #fff' : ''}`,
      onclick: () => act('select_cut', { index: i }) }, String(i + 1)));
    x += w;
    if (i < cuts.length - 1 && transLabel(c, false) !== 'Straight cut' && transLabel(c, false) !== 'End') strip.appendChild(h('div', { class: 'dia', style: `left:${x}%` }));
  });
  strip.appendChild(h('div', { class: 'mark', style: `left:${target / scale * 100}%` }, h('span', { text: target + ' s target' })));
  const shown = Math.round(total * 100) / 100;
  return h('div', { class: 'card', style: 'padding-bottom:8px' },
    h('div', { class: 'row' }, h('b', { style: 'font-size:14px;font-weight:600', text: shown + ' seconds' }),
      h('span', { class: 'mute grow', text: 'of ' + target + ' s target' }), h('span', { class: 'mute' }, '◆ transition')),
    p.over ? h('div', { class: 'badline', style: 'margin-top:8px', text: 'The cuts add up to ' + shown + ' s, over your ' + target + ' s target.' }) : null,
    strip, h('div', { class: 'scale' }, [0, 1, 2, 3, 4].map(k => h('span', { style: `left:${k * 25}%`, text: tickLabel(scale * k / 4) }))));
}
function cutTable(s) {
  const p = s.plan || {}, cuts = p.cuts || [], busy = !!s.busy;
  /* With no usable transition ticked, Plan cuts makes straight cuts: say so beside it. */
  const noTrans = !(((s.transitions || {}).items || []).some(x => x.on && works(x)));
  const transNote = noTrans ? h('span', { class: 'small', style: 'margin-right:6px' }, 'No transitions selected: cuts will be straight. ',
    h('button', { class: 'logtoggle', type: 'button', onclick: () => { ui.open = 'transitions'; render(); } }, 'Choose transitions')) : null;
  const tbl = h('table', {}, h('tr', {}, ['#', 'Picture', 'Clip', 'Start', 'End', 'Length', 'Then', 'Move or remove'].map(x => h('th', { text: x }))));
  cuts.forEach((c, i) => {
    const tl = transLabel(c, i === cuts.length - 1);
    const then = (tl === 'Straight cut' || tl === 'End') ? tl : tl + ', ' + (c.frames || 0) + ' f';
    tbl.appendChild(h('tr', { class: 'click' + (i === p.selected ? ' sel' : ''), onclick: () => act('select_cut', { index: i }) },
      h('td', { text: i + 1 }), h('td', {}, h('div', { class: 'thumb' }, picture(c.thumb, i + 1))), h('td', { text: c.clip }),
      h('td', { class: 'mono', text: clock(c.start) }), h('td', { class: 'mono', text: clock(c.end) }), h('td', { class: 'mono', text: secs(c.length ?? c.seconds) }),
      h('td', { class: 'mute', text: then }),
      h('td', { onclick: e => e.stopPropagation() }, btn('▲', () => act('move_cut', { index: i, delta: -1 }), 'mini', busy || i === 0), t(' '),
        btn('▼', () => act('move_cut', { index: i, delta: 1 }), 'mini', busy || i === cuts.length - 1), t(' '),
        btn('✕', () => act('remove_cut', { index: i }), 'mini', busy))));
  });
  return h('div', { class: 'card grow col', style: 'gap:6px' },
    h('div', { class: 'row wraprow' }, h('b', { style: 'font-size:14px;font-weight:600' }, 'Cuts'), h('span', { class: 'mute grow' }, 'click one to see it large'),
      h('div', { class: 'seg2' + (busy ? ' off' : '') }, [['auto', 'Automatic'], ['marked', 'Marked in Resolve']].map(([k, l]) =>
        h('button', { type: 'button', class: p.source === k ? 'on' : '', disabled: busy, onclick: () => act('set_source', { source: k }) }, l))),
      transNote, btn('Plan cuts', () => { if (!p.hand_edited) act('plan_cuts');
        else if (window.confirm('You changed the cut list by hand. Planning again replaces it. Plan again?')) act('plan_cuts', { confirm: true }); }, '', busy)),
    h('div', { class: 'tablewrap', 'data-k': 'cuts' }, tbl, cuts.length ? null : h('div', { class: 'small', style: 'padding:10px 8px', text: 'No cuts planned yet.' })));
}

/* ----- Talking head ----- */
function talk(s) {
  const tk = s.talk || {}, ex = s.export || {}, busy = !!s.busy;
  const still = h('div', { class: 'card' }, h('div', { class: 'head', style: 'margin-bottom:8px' }, h('b', {}, 'Still photo'), h('span', { class: 'sum' }, 'from the frame at the playhead')),
    h('div', { class: 'row' }, btn('Grab still', () => act('grab_still'), 'grow', busy), btn('Export photo', () => act('export_photo'), 'grow', busy)),
    h('label', { class: 'row', style: 'margin-top:10px;cursor:pointer' }, box(!!tk.alsoRender, () => act('set_talk', { alsoRender: !tk.alsoRender }), busy),
      t('Also render with this render preset')),
    h('div', { class: 'lbl', style: 'margin-top:8px' }, 'Render preset for the still'),
    select(ex.presets || [], ex.stillPreset, v => act('set_still_preset', { preset: v }), busy, '', true));
  return h('div', { class: 'main', style: 'justify-content:center;align-items:flex-start' },
    h('div', { class: 'col', style: 'width:640px;max-width:100%' }, still));
}

/* ----- Photos ----- */
function photos(s) {
  const P = s.photos || {}, items = P.items || [], U = ui.photo, busy = !!s.busy, on = !!P.available && !busy && !!s.connected;
  const nT = items.filter(x => x.ticked).length;
  const shown = items.filter(x => U.filter === 'all' || x.ticked);
  let ci = items.findIndex(x => x.id === P.current); if (ci < 0 && items.length) ci = 0;
  const cur = items[ci] || null;
  const grid = h('div', { class: 'grid', 'data-k': 'thumbs' }, shown.map(x => {
    const i = items.indexOf(x);
    return h('div', { class: 'ph' + (cur && x.id === cur.id ? ' sel' : ''), onclick: () => act('photo_select', { id: x.id }) },
      picture(x.thumb, i + 1), box(!!x.ticked, () => act('photo_tick', { id: x.id, ticked: !x.ticked }), !on),
      h('small', {}, t(x.name)));
  }));
  if (!shown.length) grid.appendChild(h('div', { class: 'small', style: 'grid-column:1/3', text: items.length ? 'No photos here.' : 'No photos yet. Press Import photos.' }));
  const left = h('div', { class: 'col photoleft', 'data-k': 'photoleft' }, h('div', { class: 'card col', style: 'flex:1;gap:8px' },
    h('div', { class: 'head' }, h('b', {}, 'Your photos'), h('span', { class: 'sum', text: nT + ' of ' + items.length + ' selected' })),
    h('div', { class: 'row wraprow', style: 'gap:6px' }, btn('Select all', () => act('photo_tick_all'), 'mini', !on || !items.length),
      btn('Invert', () => act('photo_invert'), 'mini', !on || !items.length), h('div', { class: 'grow' }),
      btn('Import photos', () => act('photo_import'), 'mini', !on)),
    h('div', { class: 'seg2' }, [['ticked', 'Selected (' + nT + ')'], ['all', 'All (' + items.length + ')']].map(([k, l]) =>
      h('button', { type: 'button', class: U.filter === k ? 'on' : '', onclick: () => { U.filter = k; render(); } }, l))),
    grid));
  /* Large view of the chosen photo. Screen-only preview. */
  const frame = h('div', { class: 'frame' }, h('div', { class: 'layer' },
    cur ? picture(cur.thumb, ci + 1) : h('div', { style: 'width:100%;height:100%;background:var(--bg-field)' })));
  const center = h('div', { class: 'col grow', 'data-k': 'photomid' },
    h('div', { class: 'card col', style: 'flex:1;gap:8px' },
      h('div', { class: 'row wraprow' }, h('b', { style: 'font-size:14px;font-weight:600;overflow-wrap:anywhere;min-width:0', text: cur ? cur.name : 'No photo' }),
        cur ? h('span', { class: 'mute', text: (ci + 1) + ' of ' + items.length }) : null,
        h('span', { class: 'mono grow', style: 'margin-left:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis', text: cur && cur.camera ? cur.camera : '' })),
      h('div', { class: 'stage' }, frame)));
  const right = h('div', { class: 'col photoside', 'data-k': 'pside' },
    h('div', { class: 'card' }, h('div', { class: 'head', style: 'margin-bottom:8px' }, h('b', {}, 'Save as')),
      P.note ? h('div', { class: P.noteKind === 'error' ? 'warnline' : 'small', style: 'margin-bottom:8px', text: P.note }) : null,
      h('div', {}, h('b', {}, 'PNG · 16-bit · Size: Original')),
      h('div', { class: 'small', style: 'margin-top:6px', text: 'No color file is put on any photo. Raw DNG photos export as Resolve shows them, with no color conversion.' }),
      h('div', { class: 'row', style: 'margin-top:10px;gap:8px' },
        box((s.export || {}).photoPreviews !== false, () => act('set_photo_previews', { on: (s.export || {}).photoPreviews === false }), busy),
        h('span', { class: 'small', text: 'Show the small picture stored in each photo file' })),
      h('div', { class: 'lbl', style: 'margin-top:10px' }, 'Folder'),
      h('div', { class: 'row', style: 'gap:8px' }, h('div', { class: 'field grow', title: P.folder || '' }, P.folder ? pathText(P.folder) : 'Not chosen'), btn('Browse', () => act('photo_browse_folder'), 'mini', !on))));
  return h('div', { class: 'main' }, left, center, right);
}

/* ----- Bottom bar ----- */
function logLine(s, lead) {
  const last = (s.log || [])[(s.log || []).length - 1];
  /* The last line may end in "…" (Show activity has it whole); the button always stays in view. */
  return h('div', { class: 'logline logrow', style: 'margin-top:4px' },
    h('span', { class: 'lt', title: last ? last.time + ' ' + last.text : '' }, last ? [h('span', { class: 't', text: last.time }), t(' ' + last.text)] : null),
    h('button', { class: 'logtoggle', type: 'button', onclick: () => { ui.showLog = !ui.showLog; render(); } }, ui.showLog ? '▾ Hide activity' : '▴ Show activity'));
}
function buildButtons(s) {
  const busy = !!s.busy, p = s.plan || {}, noCuts = !(p.cuts || []).length, off = busy || !s.connected || p.over || noCuts;
  /* A Done bar's Open folder is the one primary button; the build buttons stay plain beside it. */
  const pri = s.result && s.result.kind === 'done' && s.result.path ? '' : 'pri';
  if (ui.tab === 'talk') return [];
  if (ui.tab === 'photos') { const ph = s.photos || {}, n = (ph.items || []).length, nT = (ph.items || []).filter(x => x.ticked).length, o = busy || !s.connected || !ph.available || !n;
    return [btn('Make the album only', () => act('photo_album_only'), '', o || !nT), btn('Export selected photos (' + nT + ')', () => act('photo_export'), pri, o || !nT)]; }
  const go = r => () => act('build', { render: r, edits: typedEdits(s) });
  const keep = b => { b.addEventListener('mousedown', e => e.preventDefault()); return b; };
  return [keep(btn('Build timeline only', go(false), '', off)), keep(btn('Build and render', go(true), pri, off))];
}
function bottomBar(s) {
  if (s.job) {
    /* No percent known: no number and no bar (never a false 0%). */
    const known = typeof s.job.percent === 'number' && isFinite(s.job.percent);
    const pc = known ? Math.max(0, Math.min(100, s.job.percent)) : 0;
    return h('div', { class: 'bar' }, h('div', { class: 'grow' },
      h('div', { class: 'row' }, h('b', { style: 'font-size:14px;font-weight:600', text: s.job.title }), h('span', { class: 'mute grow', text: s.job.detail || '' }), known ? h('b', { text: Math.round(pc) + '%' }) : null),
      known ? h('div', { class: 'prog', role: 'progressbar', 'aria-valuenow': Math.round(pc) }, h('i', { style: `width:${pc}%` })) : null),
      /* Plan cuts can be stopped while it reads the videos; the cut list stays as it was. */
      s.job.canStop ? btn('Stop', () => act('stop_planning')) : null, buildButtons(s));
  }
  /* Ahead of an older result bar: its buttons would be refused, so it could not be dismissed. */
  if (s.blocked) return h('div', { class: 'bar' }, h('div', { class: 'grow' }, h('div', { class: 'mute' }, 'Nothing can be done with this DRS. Companion needs DaVinci Resolve Studio 21.2 or newer.'), logLine(s)));
  if (s.unproven && !s.connected) return h('div', { class: 'bar' }, h('div', { class: 'grow' }, h('div', { class: 'mute' }, 'Waiting for DaVinci Resolve Studio 21.2 or newer. Nothing else can be done until it answers.'), logLine(s)));
  if (s.result) {
    const done = s.result.kind === 'done';
    /* Title on one line; the text on its own line under it, so neither is squeezed. */
    return h('div', { class: 'bar' + (done ? '' : ' bad') }, h('div', { class: 'grow' },
      h('div', { class: 'row' }, h('span', { class: 'pill ' + (done ? 'ok' : 'badp') }, done ? '✓ Done' : 'Stopped'),
        h('b', { class: 'bartitle', text: s.result.title }),
        done ? null : h('button', { class: 'logtoggle', type: 'button', onclick: () => { ui.showLog = !ui.showLog; render(); } }, '▴ Show activity')),
      h('div', { class: done ? 'mute bartext' : 'bartext', title: s.result.text || '', text: s.result.text || '' }),
      done && s.result.path ? h('div', { class: 'logline pathline', style: 'margin-top:4px', title: s.result.path }, pathText(s.result.path)) : null),
      done && s.result.path ? btn('Open folder', () => act('open_folder'), 'pri') : null,
      btn('Close', () => act('dismiss_result')), buildButtons(s));
  }
  if (!s.connected) return h('div', { class: 'bar' }, h('div', { class: 'grow' }, h('div', { class: 'mute' }, 'Nothing can be built until Resolve is connected.'), logLine(s)));
  const lead = ui.tab === 'photos' ? 'Works in a new photo album. Your photo files are never rewritten.'
    : ui.tab === 'talk' ? 'Saves a new photo file. Your timeline is not changed.'
    : 'Always builds a new timeline. Your existing work is not changed.';
  return h('div', { class: 'bar' }, h('div', { class: 'grow' }, h('div', { class: 'mute', text: lead }), logLine(s)), buildButtons(s));
}

/* ----- Dialogs ----- */
/* Help: the guide and the log folder open in Windows, outside Companion. */
function helpDialog(s) {
  const close = () => { ui.help = false; render(); };
  const upOn = (s.newer || {}).on !== false;
  return h('div', { class: 'veil', 'data-k': 'veil-help' }, h('div', { class: 'card panel', 'data-k': 'dlg-help', role: 'dialog', 'aria-label': 'Help', style: 'width:520px' },
    h('h2', {}, 'Help'),
    h('div', { class: 'mute', text: 'DRS Companion' + (s.version ? ', version ' + s.version : '') }),
    h('div', { class: 'col', style: 'gap:12px;margin-top:18px' },
      h('div', { class: 'row' }, h('span', { class: 'grow', text: 'How to use Companion, step by step.' }),
        btn('Open the guide', () => act('open_guide'))),
      h('div', { class: 'row' }, h('span', { class: 'grow', text: "Companion's logs, for when something went wrong." }),
        btn('Open the log folder', () => act('open_logs'))),
      /* The newer-version check: on until this box is cleared; off means Companion never asks. */
      h('label', { class: 'row', style: 'gap:8px;cursor:pointer' }, box(upOn, () => act('set_update_check', { on: !upOn })),
        h('span', { class: 'grow', text: 'Check online for a newer Companion each time it starts' })),
      h('div', { class: 'small', style: 'margin-top:-6px', text: 'Companion asks GitHub once per start. It only shows a notice: nothing is downloaded or installed.' })),
    h('div', { class: 'row', style: 'margin-top:22px;justify-content:flex-end' }, btn('Close', close))));
}
function newProject(s) {
  const niu = s.nameInUse;
  if (niu && !ui.newName) ui.newName = niu.name;
  const name = ui.newName.trim();
  const clash = niu && name === niu.name;
  /* The box keeps the focus after Enter or Escape, and no redraw happens while it has it, so leave
     it first; otherwise the dialog would stay on screen. */
  const leave = () => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); };
  const close = () => { ui.newProject = false; ui.newName = ''; if (niu) ui.dismissedNiu = JSON.stringify(niu); if (FILE) state.nameInUse = null; leave(); render(); };
  /* Read when pressed: the button and Enter work whatever the box held when it was drawn. */
  const offNow = () => { const v = ui.newName.trim(); return !v || !!(niu && v === niu.name) || !!(state && state.busy); };
  const submit = () => { const v = ui.newName.trim(); if (offNow()) return; ui.newProject = false; ui.newName = ''; leave(); render(); act('new_project', { name: v }); };
  return h('div', { class: 'veil', 'data-k': 'veil-new' }, h('div', { class: 'card panel', 'data-k': 'dlg-new', role: 'dialog', 'aria-label': 'New project' },
    h('h2', {}, 'New project'), h('div', { class: 'lbl' }, 'Name'),
    h('input', { class: 'field', value: ui.newName, 'data-f': 'newname', maxlength: 120, style: clash ? 'border-color:var(--status-bad)' : '',
      oninput: e => { ui.newName = e.target.value; const b = app.querySelector('#create'); if (b) { const off = offNow(); b.disabled = off; b.classList.toggle('off', off); } },
      onkeydown: e => { if (e.key === 'Enter') submit(); if (e.key === 'Escape') close(); } }),
    clash ? h('div', { class: 'badline', style: 'margin-top:10px', text: 'A project called ' + niu.name + ' already exists. Choose another name.' }) : null,
    clash && niu.free ? h('div', { class: 'row', style: 'margin-top:14px' }, h('span', { class: 'grow' }, 'Free name: ', h('b', { text: niu.free })),
      btn('Use this name', () => { ui.newName = niu.free; render(); })) : null,
    h('div', { class: 'row', style: 'margin-top:22px' }, h('span', { class: 'mute grow' }, 'The open project is saved first.'),
      btn('Cancel', close),
      (() => { const b = btn('Create project', submit, 'pri'); b.id = 'create';
        const off = !name || !!clash || !!s.busy; b.disabled = off; b.classList.toggle('off', off); return b; })())));
}
/* The Projects list: the projects in DRS's current project folder. Ticks are for Delete only; each
   row has its own Open, so an Open press can never delete. Ticks are dropped when the list changes. */
function openProjects() { ui.projTicks = []; ui.projVersion = null; act('list_projects'); }
function projectsDialog(s) {
  const P = s.projects, busy = !!s.busy, names = P.names || [];
  if (P.version !== ui.projVersion) { ui.projVersion = P.version; ui.projTicks = []; }
  const ticked = names.filter(n => ui.projTicks.includes(n)); /* list order, as shown */
  const tick = n => { ui.projTicks = ui.projTicks.includes(n) ? ui.projTicks.filter(x => x !== n) : ui.projTicks.concat([n]); render(); };
  const close = () => { ui.projTicks = []; act('close_projects'); };
  const isOpen = n => n === P.open && P.openSaved;
  const rows = P.loading ? h('div', { class: 'mute', style: 'padding:8px', text: 'Reading the project list…' })
    : names.length ? names.map(n => h('div', { class: 'projrow' + (ui.projTicks.includes(n) ? ' sel' : '') },
        box(ui.projTicks.includes(n), () => tick(n), busy),
        h('span', { class: 'grow', title: n, text: n }), isOpen(n) ? h('span', { class: 'mute', text: '(open)' }) : null,
        btn('Open', () => openOne(s, n, P.version), 'mini', busy || isOpen(n))))
    : h('div', { class: 'mute', style: 'padding:8px', text: 'There are no projects in this folder.' });
  return h('div', { class: 'veil', 'data-k': 'veil-projects' }, h('div', { class: 'card panel', 'data-k': 'dlg-projects', role: 'dialog', 'aria-label': 'Projects', style: 'width:560px' },
    h('h2', {}, 'Projects'),
    h('div', { class: 'mute', style: 'margin-bottom:8px' }, 'The projects in DRS’s current project folder' + (P.folder ? ' (' + P.folder + ')' : '') + '. Select projects to delete them.'),
    h('div', { class: 'projlist', 'data-k': 'projects' }, rows),
    h('div', { class: 'row', style: 'margin-top:18px' }, h('span', { class: 'mute grow' }, 'Deleting cannot be undone.'),
      btn('Close', close),
      btn('Delete (' + ticked.length + ')', () => deleteProjects(P, ticked), 'pri', busy || !ticked.length || P.loading))));
}
/* One question names every ticked project; the same array it was built from is sent. */
function deleteProjects(P, ticked) {
  const names = ticked.slice(), version = P.version;
  let ask = 'Delete ' + (names.length === 1 ? 'this project' : 'these ' + names.length + ' projects') + ' from DRS?\n\n' + names.join('\n') +
    '\n\nThis cannot be undone. There is no backup copy. Footage files are not touched.';
  /* A saved project that is open is saved and closed first; DRS's blank, never-saved project can
     share a saved project's name (Untitled Project), and then that saved one is not deleted. */
  if (names.includes(P.open) && P.openSaved) ask += '\n\n' + P.open + ' is open: Companion saves it and closes it first.';
  else if (names.includes(P.open)) ask += '\n\nDRS’s blank ' + P.open + ' is open, so the saved ' + P.open + ' is not deleted. Open another project in DRS first to delete it.';
  ask += ' Large projects can take a minute.';
  if (!window.confirm(ask)) return;
  ui.projTicks = [];
  act('delete_projects', { names, version });
}
function openOne(s, name, version) {
  const p = s.plan || {}, picked = (s.clips || []).some(c => c.picked);
  if (((p.cuts || []).length || picked) && !window.confirm('Open ' + name + '? Companion saves the open project first. ' +
    "Companion's picks and cut list are cleared; your choices stay.")) return;
  act('open_project', { name, version });
}
function firstStart(s) {
  /* Take the server's folder at first and whenever Browse changes it. */
  if (ui.firstFolder === null || s.firstStart.folder !== ui.firstSeen) { ui.firstFolder = s.firstStart.folder || ''; ui.firstSeen = s.firstStart.folder; }
  return h('div', { class: 'card panel firstpanel', 'data-k': 'card-first' },
    h('div', { class: 'row' }, logoSvg(), h('div', { class: 'name' }, 'Welcome to DRS Companion')),
    h('h2', {}, 'Where should your exports go?'),
    h('div', { class: 'mute', style: 'margin-bottom:12px' }, 'The folder is created if it does not exist. You can change it later.'),
    h('div', { class: 'row', style: 'gap:8px' }, input(ui.firstFolder, v => { ui.firstFolder = v; }, { 'data-f': 'firstfolder', class: 'field grow',
      oninput: e => { ui.firstFolder = e.target.value; const b = app.querySelector('#firststart'); if (b) { const off = !e.target.value.trim(); b.disabled = off; b.classList.toggle('off', off); } } }),
      btn('Browse', () => act('browse_export_folder'))),
    h('div', { class: 'row', style: 'margin-top:24px' }, h('span', { class: 'mute grow' }, 'A desktop shortcut will be added.'),
      (() => { const b = btn('Start', () => { const folder = ui.firstFolder.trim(); if (folder) act('first_start', { folder }); }, 'pri'); b.id = 'firststart';
        const off = !ui.firstFolder.trim(); b.disabled = off; b.classList.toggle('off', off); return b; })()));
}

/* Sample 'packs' shows the end of the side column (installed packs, frame lengths). */
if (FILE && HASH === 'rescue') { silent = true; rescue = { port: 0, token: '' }; }
if (FILE) { render(); updateRescue(); if (HASH === 'packs') { const sd = app.querySelector('.side'); if (sd) sd.scrollTop = sd.scrollHeight; } } else { poll(); pollTimer = setInterval(poll, 500); }
})();
