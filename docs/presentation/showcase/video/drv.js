// Frame driver for the EffectShield demo video. Runs the film engine on a virtual clock,
// composes each 1920x1080 frame and POSTs it to the local server, which pipes it to ffmpeg.
(async () => {
const FPS = 30, FD = 1000 / FPS, S = SEG;
const out = document.getElementById('out'), o = out.getContext('2d');
const BG = '#0B1220', FG = '#ECE6DA', MUTE = '#8E9AAF', HEATc = '#FF7A45', COOLc = '#5CC8FF', CARD = '#131C2E';
const SERIF = '"Instrument Serif"', INTER = 'Inter', MONO = '"JetBrains Mono"';
const log = s => fetch('/log', { method: 'POST', body: S.id + ': ' + s });
try {
  for (const f of ['24px "Patrick Hand"', '24px "Courier Prime"', '700 24px "Courier Prime"', '24px Inter', '500 24px Inter',
    '600 24px Inter', '24px "Instrument Serif"', '24px "JetBrains Mono"', '500 24px "JetBrains Mono"'])
    await document.fonts.load(f, 'Aa0°·“”’');
  await document.fonts.ready;
} catch (e) { log('font ' + e); }

const send = (path, cv) => new Promise(r => cv.toBlob(b => fetch(path, { method: 'POST', body: b }).then(r), 'image/png'));
function T(s, X, Y, font, col, al, ls) {
  o.font = font; o.fillStyle = col; o.textAlign = al || 'left'; o.letterSpacing = ls || '0px'; o.fillText(s, X, Y); o.letterSpacing = '0px';
}
function wrapT(s, w, font) {
  o.font = font; const L = []; let l = '';
  for (const t of s.split(' ')) { const u = l ? l + ' ' + t : t; if (o.measureText(u).width > w && l) { L.push(l); l = t } else l = u }
  L.push(l); return L;
}
const ease = u => u <= 0 ? 0 : u >= 1 ? 1 : 1 - Math.pow(1 - u, 3);
function item(t, d, fn) {                       // fade-and-rise entrance
  const a = ease((t - d) / 0.7); if (a <= 0) return;
  o.save(); o.globalAlpha = a; o.translate(0, (1 - a) * 28); fn(); o.restore();
}
function fade(t, dur) {
  const a = Math.min(1, Math.max(0, 1 - t / 0.4, 1 - (dur - t) / 0.45));
  if (a > 0) { o.fillStyle = 'rgba(11,18,32,' + a + ')'; o.fillRect(0, 0, 1920, 1080); }
}
function header(eb, title, idx) {
  T(eb.toUpperCase(), 64, 84, '500 22px ' + MONO, HEATc, 'left', '3px');
  T(title, 64, 156, '400 60px ' + SERIF, FG);
  if (idx) T(idx, 1856, 84, '500 22px ' + MONO, MUTE, 'right', '3px');
}
function footer(l, r) { T(l, 64, 1052, '400 19px ' + MONO, MUTE); if (r) T(r, 1856, 1052, '400 19px ' + MONO, MUTE, 'right'); }
function rr(X, Y, w, h, r, fill) { o.beginPath(); o.roundRect(X, Y, w, h, r); o.fillStyle = fill; o.fill(); }
function chip(s, X, Y, ok) {
  o.font = '600 22px ' + MONO; o.letterSpacing = '2px'; const w = o.measureText(s).width + 30; o.letterSpacing = '0px';
  rr(X, Y - 30, w, 42, 8, ok ? 'rgba(92,200,255,.16)' : 'rgba(255,122,69,.18)'); T(s, X + 15, Y, '600 22px ' + MONO, ok ? COOLc : HEATc, 'left', '2px');
}
function stillFrame(m, now, withSub) {           // one engine frame at sim minute m (boil follows `now`)
  sd = (Math.floor(now / 180) % 9 + 1) * 9973; x.clearRect(0, 0, W, H);
  scene(m, now); bubbles(m); bands(now); if (withSub) sub(m);
}

// ---------- cards ----------
function intro(t) {
  item(t, 0.3, () => T('EFFECTSHIELD · DEMO FILM', 128, 300, '500 26px ' + MONO, HEATc, 'left', '4px'));
  item(t, 0.6, () => T('When the sensors lie', 120, 440, '400 140px ' + SERIF, FG));
  item(t, 1.4, () => wrapT(S.lede, 1560, '400 38px ' + INTER).forEach((l, i) => T(l, 128, 540 + i * 54, '400 38px ' + INTER, FG)));
  item(t, 2.4, () => wrapT(S.note, 1560, '400 28px ' + INTER).forEach((l, i) => T(l, 128, 760 + i * 42, '400 28px ' + INTER, MUTE)));
  item(t, 3.0, () => T(S.names, 128, 1000, '400 20px ' + MONO, MUTE, 'left', '2px'));
}
function readRoom(t) {
  header('Before the films', 'How to read the room', '');
  const now = t * 1000 + 40000; stillFrame(S.m, now, true);
  o.drawImage(cv, 32, 196);
  const k = 1856 / 1664, n = S.marks.length;
  const MT = S.mt || S.marks.map((_, i) => 0.9 + i * S.step), TL = S.tl || (0.9 + n * S.step);
  let cur = -1; MT.forEach((m, i) => { if (t >= m) cur = i; });
  S.marks.forEach((mk, i) => {
    if (t < MT[i]) return;
    const X = 32 + mk[0] * k, Y = 196 + mk[1] * k, u = t - MT[i];
    if (i === cur && t < TL) {
      const p = (u % 1.0), rad = 26 + p * 26;
      o.beginPath(); o.arc(X, Y, rad, 0, 6.2832); o.strokeStyle = 'rgba(255,122,69,' + (1 - p) + ')'; o.lineWidth = 4; o.stroke();
    }
    o.beginPath(); o.arc(X, Y, 24 * ease(u / 0.3), 0, 6.2832); o.fillStyle = HEATc; o.fill();
    o.lineWidth = 3; o.strokeStyle = BG; o.stroke();
    T(String(i + 1), X, Y + 9, '600 26px ' + INTER, BG, 'center');
  });
  if (cur >= 0 && t < TL) {
    const mk = S.marks[cur], a = ease((t - MT[cur]) / 0.35);
    o.save(); o.globalAlpha = a;
    o.beginPath(); o.arc(84, 1024, 22, 0, 6.2832); o.fillStyle = HEATc; o.fill();
    T(String(cur + 1), 84, 1033, '600 26px ' + INTER, BG, 'center');
    T(mk[2], 124, 1035, '600 34px ' + INTER, FG); o.font = '600 34px ' + INTER; const w = o.measureText(mk[2]).width;
    T(mk[3], 124 + w + 18, 1035, '400 34px ' + INTER, MUTE); o.restore();
  } else if (t >= TL) item(t, TL, () => T(S.last, 64, 1035, '400 32px ' + INTER, FG));
}
function takes(t) {
  item(t, 0.3, () => T(S.eb, 128, 190, '500 24px ' + MONO, HEATc, 'left', '4px'));
  item(t, 0.5, () => T(S.title, 120, 290, '400 84px ' + SERIF, FG));
  S.rows.forEach((r, i) => item(t, 1.2 + i * 0.4, () => {
    const Y = 400 + i * 96, dim = i === 0 ? 0.45 : 1;
    o.globalAlpha *= dim;
    T(r[0], 128, Y + 12, '500 22px ' + MONO, MUTE, 'left', '3px');
    T(r[1], 300, Y + 12, '600 34px ' + INTER, i === 5 ? COOLc : FG);
    wrapT(r[2], 1110, '400 27px ' + INTER).forEach((l, j) => T(l, 750, Y + 10 + j * 34, '400 27px ' + INTER, MUTE));
  }));
}
function ext(t) {
  item(t, 0.3, () => T(S.eb, 128, 250, '500 24px ' + MONO, HEATc, 'left', '4px'));
  item(t, 0.5, () => T(S.title, 120, 360, '400 96px ' + SERIF, FG));
  S.lines.forEach((s, i) => item(t, 1.4 + i * 1.2, () => {
    const Y = 480 + i * 120;
    o.beginPath(); o.arc(150, Y - 12, 24, 0, 6.2832); o.fillStyle = CARD; o.fill(); o.strokeStyle = HEATc; o.lineWidth = 2.5; o.stroke();
    T(String(i + 1), 150, Y - 3, '600 26px ' + INTER, HEATc, 'center');
    wrapT(s, 1560, '400 36px ' + INTER).forEach((l, j) => T(l, 200, Y + j * 48, '400 36px ' + INTER, FG));
  }));
  item(t, 5.2, () => T(S.note, 128, 900, '400 22px ' + MONO, MUTE, 'left', '2px'));
}
function outro(t) {
  item(t, 0.3, () => T(S.eb, 128, 140, '500 24px ' + MONO, HEATc, 'left', '4px'));
  item(t, 0.5, () => T(S.title, 120, 232, '400 80px ' + SERIF, FG));
  S.rows.forEach((r, i) => item(t, 1.1 + i * 0.3, () => {
    const Y = 330 + i * 70 + (i >= 6 ? 56 : 0);
    T(r[0], 128, Y, '500 22px ' + MONO, MUTE, 'left', '3px');
    T(r[1], 300, Y, '500 32px ' + INTER, FG);
    chip(r[2], 1040, Y + 2, r[2] === 'SAFE');
    T(r[3], 1220, Y, '400 30px ' + INTER, FG);
  }));
  item(t, 1.1 + 6 * 0.3, () => T(S.sep, 128, 330 + 6 * 70 + 4, '500 20px ' + MONO, HEATc, 'left', '3px'));
  item(t, 4.6, () => S.notes.forEach((s, i) => T(s, 128, 950 + i * 40, '400 26px ' + INTER, MUTE)));
}
function chart(t) {
  header(S.eb, S.title, '');
  const X0 = 210, X1 = 1800, Y0 = 880, Y1 = 250, xm = m => X0 + (X1 - X0) * m / S.xmax,
    yv = v => Y0 - (Y0 - Y1) * (v - S.ymin) / (S.ymax - S.ymin);
  o.fillStyle = 'rgba(255,122,69,0.12)'; o.fillRect(xm(S.fz[0]), Y1, xm(S.fz[1]) - xm(S.fz[0]), Y0 - Y1);
  T('sensor frozen', (xm(S.fz[0]) + xm(S.fz[1])) / 2, Y0 - 16, '500 20px ' + INTER, HEATc, 'center');
  o.strokeStyle = 'rgba(236,230,218,0.10)'; o.lineWidth = 2;
  for (const v of S.yt) { o.beginPath(); o.moveTo(X0, yv(v)); o.lineTo(X1, yv(v)); o.stroke();
    T(v.toLocaleString('en-US'), X0 - 18, yv(v) + 8, '400 22px ' + INTER, MUTE, 'right'); }
  for (const m of S.xt) T(String(m), xm(m), Y0 + 38, '400 22px ' + INTER, MUTE, 'center');
  T('simulated minutes', X1, Y0 + 72, '400 22px ' + INTER, MUTE, 'right');
  T('true CO₂ (ppm)', X0 - 18, Y1 - 24, '500 22px ' + INTER, MUTE, 'right');
  o.strokeStyle = 'rgba(236,230,218,0.35)'; o.beginPath(); o.moveTo(X0, Y0); o.lineTo(X1, Y0); o.stroke();
  o.setLineDash([10, 9]); o.strokeStyle = HEATc; o.lineWidth = 2.5;
  o.beginPath(); o.moveTo(X0, yv(S.thr)); o.lineTo(X1, yv(S.thr)); o.stroke(); o.setLineDash([]);
  T(S.thrlab, X1, yv(S.thr) - 14, '500 22px ' + INTER, HEATc, 'right');
  const u = Math.max(0, Math.min(1, (t - S.d0) / (S.d1 - S.d0))), mmax = S.xmax * u;
  [...S.series].reverse().forEach(sr => {          // no-protection line drawn last, so its shared start shows
    o.strokeStyle = sr.col; o.lineWidth = 5; o.lineJoin = 'round'; o.setLineDash(sr.dash ? [14, 10] : []);
    o.beginPath(); let started = false;
    for (const [m, v] of sr.pts) { if (m > mmax) break; const X = xm(m), Y = yv(v);
      if (!started) { o.moveTo(X, Y); started = true; } else o.lineTo(X, Y); }
    o.stroke(); o.setLineDash([]);
  });
  if (t >= S.dl) S.marks.forEach(mk => item(t, S.dl, () => {
    const X = xm(mk[0]), Y = yv(mk[1]);
    o.beginPath(); o.arc(X, Y, 9, 0, 6.2832); o.fillStyle = mk[3]; o.fill();
    T(mk[2], X + (mk[4] || 18), Y + (mk[5] || 8), '500 22px ' + INTER, mk[3], mk[4] < 0 ? 'right' : 'left');
  }));
  let lx = X0;
  S.series.forEach(sr => {
    o.strokeStyle = sr.col; o.lineWidth = 5; o.setLineDash(sr.dash ? [14, 10] : []);
    o.beginPath(); o.moveTo(lx, 1012); o.lineTo(lx + 56, 1012); o.stroke(); o.setLineDash([]);
    T(sr.lab, lx + 72, 1020, '400 24px ' + INTER, FG); o.font = '400 24px ' + INTER;
    lx += 72 + o.measureText(sr.lab).width + 64;
  });
}
const CARDS = { intro, read: readRoom, takes, ext, outro, chart };

// ---------- main loop ----------
try {
  if (S.kind === 'film') {
    const dur = TT + TE + HO, nF = Math.floor(dur * FPS);
    for (let k = 0; k < nF; k++) {
      const VT = k * FD; fr(VT);
      o.fillStyle = BG; o.fillRect(0, 0, 1920, 1080);
      header(S.eb, S.title, S.idx); o.drawImage(cv, 32, 232); footer(S.fl, S.fr);
      fade(VT / 1000, dur); await send('/frame/' + S.id, out);
    }
  } else {
    const nF = Math.floor(S.dur * FPS);
    for (let k = 0; k < nF; k++) {
      const t = k / FPS; o.fillStyle = BG; o.fillRect(0, 0, 1920, 1080);
      CARDS[S.kind](t); fade(t, S.dur); await send('/frame/' + S.id, out);
    }
  }
  if (S.poster) {                               // 2x still for the PDF version of the slide
    window.devicePixelRatio = 2; window.innerWidth = 1664; window.innerHeight = 690; fit();
    stillFrame(S.poster, 41000, true); await send('/png/' + S.id, cv);
  }
} catch (e) { await log('ERR ' + e + ' ' + (e.stack || '')); }
await fetch('/done/' + S.id, { method: 'POST', body: '' });
})();
