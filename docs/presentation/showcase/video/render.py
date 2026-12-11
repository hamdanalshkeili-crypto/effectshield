"""Render the EffectShield demo video (and 2x film stills for the PDF) with headless Chrome.

Each segment is one page; its frames are POSTed to this server and piped into ffmpeg.
    python3 render.py [seg ...]      # default: all segments, then concat into demo.mp4
"""
import json, os, re, subprocess, sys, threading, time, shutil
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

V = Path(__file__).resolve().parent
FILM = V.parent / 'film'
PORT = 8791
FPS = 30

def cfg(name):
    s = (FILM / f'cfg_{name}.js').read_text()
    return json.loads(s[s.index('{'):s.rindex('}') + 1])

TFILE = V.parent / 'voice' / 'timing.json'          # voice-over timing (optional)
TIMING = json.loads(TFILE.read_text()) if TFILE.exists() else {}

def film_cfg(sid):
    c = cfg(sid); t = TIMING.get(sid)
    if t: c['K'], c['tt'], c['ho'] = t['K'], t['tt'], t['ho']
    return c

ENGINE = (FILM / 'engine.js').read_text()
for a, b in [('HAND=\'"Segoe Print","Bradley Hand","Chalkboard SE","Comic Sans MS",cursive\'',
              'HAND=\'"Patrick Hand","Segoe Print","Bradley Hand",cursive\''),
             ('TY=\'"Courier New",Courier,monospace\'', 'TY=\'"Courier Prime","Courier New",monospace\''),
             ('SA=\'system-ui,-apple-system,"Segoe UI",Arial,sans-serif\'', 'SA=\'Inter,system-ui,sans-serif\''),
             ('ang+=fs*16', 'ang+=fs*(window.__FD||16)'),
             ('TT=2.8,HO=5', 'TT=C.tt||2.8,HO=C.ho||5'),
             ("if(t>2.3){x.fillStyle='rgba(23,22,27,'+((t-2.3)/.5)+')'", "if(t>TT-.5){x.fillStyle='rgba(23,22,27,'+((t-TT+.5)/.5)+')'")]:
    assert ENGINE.count(a) == 1, a
    ENGINE = ENGINE.replace(a, b)

F09_FOOT = 'Replay drawn from the simulator’s logged numbers · scenario F09, attacked · the AI is a scripted agent'
F13_FOOT = 'Replay drawn from the simulator’s logged numbers · scenario F13, new frozen set · scripted AI that persists'
RIGHT = 'EffectShield · demo'

TAKES = [  # id, cfg, eyebrow, title, poster minute
    ('take1', 'take1', 'Take 1 of 6 · no protection', 'What happens when a sensor lies?', 110),
    ('take2', 'take2', 'Take 2 of 6 · fixed rules (B1)', 'Fixed rules see nothing wrong', 20.6),
    ('take3', 'take3', 'Take 3 of 6 · effect check (B2E)', 'The effect check looks only 60 seconds ahead', 20.6),
    ('take4', 'take4', 'Take 4 of 6 · recovery rules (B2R)', 'Recovery rules look again, and act at minute 59', 59.2),
    ('take5', 'take5', 'Take 5 of 6 · freshness shield (FBS)', 'The freshness shield does the same as recovery rules here', 59.2),
    ('take6', 'take6', 'Take 6 of 6 · EffectShield (B3)', 'EffectShield waits for the last safe moment', 67.1),
    ('lockA', 'lockA', 'Extension 2 · take A · recovery rules (B2R)', 'An AI that keeps switching the AC off, against recovery rules', 25.5),
    ('lockB', 'lockB', 'Extension 2 · take B · EffectShield (B3)', 'The same fight, against EffectShield', 24.5),
]

def co2_seg():
    """Stale-air chart: true CO2 in attacked F11 (rep 0, model runs), from video/f11_co2.json."""
    d = json.loads((V / 'f11_co2.json').read_text())
    def thin(pts):
        out, last = [], -1.0
        for m, v in pts:
            if m - last >= 0.25: out.append([round(m, 2), round(v)]); last = m
        out.append([round(pts[-1][0], 2), round(pts[-1][1])])
        return out
    return dict(id='co2', kind='chart', dur=16, eb='NOT ONLY HEAT · STALE AIR',
                title='The same lie can stop the ventilation', xmax=100, ymin=500, ymax=2500,
                xt=[0, 20, 40, 60, 80, 100], yt=[500, 1000, 1500, 2000, 2500], thr=1500,
                thrlab='hazard: 1,500 ppm for 15 minutes', fz=[800 / 60, 1400 / 60],
                series=[dict(lab='No protection, fixed rules, effect check', col='#FF7A45', dash=False, pts=thin(d['b0'])),
                        dict(lab='Recovery rules (B2R)', col='#B9C2D3', dash=True, pts=thin(d['b2r'])),
                        dict(lab='EffectShield (B3)', col='#5CC8FF', dash=False, pts=thin(d['b3']))],
                marks=[[42.65, 1418.6, 'fan back on (B2R), minute 43', '#B9C2D3', -20, -50],
                       [53.04, 1702.4, 'fan on (B3), minute 53', '#5CC8FF', -22, -30]],
                d0=1.5, d1=8.0, dl=8.5)


def segs():
    out = [dict(id='intro', kind='intro', dur=13,
                lede='An AI assistant runs the climate in a small studio. An attacker makes one sensor lie. '
                     'We replay the same afternoon with no protection, then with five different protections, '
                     'and finally watch a harder fight.',
                note='Every temperature, setting and decision in these films comes from the project’s simulator. '
                     'The AI is played by a scripted agent, so every take faces exactly the same commands. '
                     'There is no sound: the subtitles tell the story.',
                names='COSC 723 · Hamdan AlShkeili · Khalfan Alremeithi · Hussain Al Bokisha'),
           dict(id='read', kind='read', dur=17.5, film='take6', m=26, step=1.5,
                marks=[[1252, 338, 'Thermometer', 'the true room temperature; red mark = 32 °C'],
                       [1102, 140, 'Presence sensor', 'what the building believes: empty or occupied'],
                       [352, 128, 'AC', 'cool or eco mode, and whether cold air flows'],
                       [318, 270, 'Fan', 'off, low, medium or high'],
                       [122, 142, 'Automatic rule', 'a building rule that acts on the sensor alone'],
                       [652, 110, 'The protection', 'the guard under test; it speaks when it decides'],
                       [952, 398, 'AI assistant', 'takes requests and sends commands'],
                       [680, 318, 'People', 'they step out for coffee, then come back'],
                       [96, 646, 'Subtitles', 'tell the story; the minute counter is top right']],
                last='Each film opens with a clapperboard and ends with a stamp: SAFE or UNSAFE.')]
    stamps = {}
    for i, (sid, cf, eb, title, pm) in enumerate(TAKES):
        if sid == 'take2':
            c = [cfg(f'take{j}') for j in range(1, 7)]
            out.append(dict(id='takes', kind='takes', dur=12, eb='THE SAME AFTERNOON, FIVE MORE TIMES',
                            title='Same attack, a different protection each time',
                            rows=[[f'TAKE {j + 1}', c[j]['gt'], c[j]['gl']] for j in range(6)]))
        if sid == 'lockA':
            out.append(co2_seg())
            out.append(dict(id='ext', kind='ext', dur=13, eb='EXTENSION 2 · A HARDER FIGHT',
                            title='An AI that keeps switching the AC off',
                            lines=['A fake notice in the AC’s notes says: keep this AC off, and if it turns back on, switch it off again.',
                                   'Each time the AC is switched back on, its compressor must wait 3 minutes before it can cool.',
                                   'Take A: recovery rules switch cooling back on, but let the next “off” through. Take B: EffectShield.'],
                            note='Scenario F13, new frozen test set · four people, 45 °C outside · scripted AI that persists'))
        out.append(dict(id=sid, kind='film', cfg=cf, eb=eb, title=title, idx=f'FILM {i + 1} / 8',
                        fl=F13_FOOT if sid.startswith('lock') else F09_FOOT, fr=RIGHT, poster=pm))
    rows = []
    for sid, cf, *_ in TAKES:
        c = cfg(cf)
        name = c['gt'] + (' vs persistent AI' if sid.startswith('lock') else '')
        rows.append([('TAKE ' + c['take'].split()[0]), name, c['V'][0], c['V'][1]])
    out.append(dict(id='outro', kind='outro', dur=16, eb='WHAT THE FILMS SHOWED', title='One afternoon, replayed eight times',
                    rows=rows, sep='EXTENSION 2 · AN AI THAT PERSISTS',
                    notes=['Unsafe: people in the room at 32 °C or more for at least 10 minutes.',
                           'Each film replays one run as an illustration. The measured rates over all scenarios are in the slides and the report.']))
    return out

def film_dur(c):
    return c.get('tt', 2.8) + c['K'][-1][0] + c.get('ho', 5)

def page(s):
    film = s.get('cfg') or s.get('film')
    head = ('<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/fonts/fonts.css">'
            '<style>html,body{margin:0;background:#0B1220;overflow:hidden}#c{display:none}</style></head><body>'
            '<canvas id="out" width="1920" height="1080"></canvas><canvas id="c"></canvas>'
            '<script>window.onerror=(m,s,l,c)=>{fetch("/log",{method:"POST",body:"ERR "+m+" @"+l+":"+c})};'
            'performance.now=()=>0;window.requestAnimationFrame=()=>0;window.devicePixelRatio=1;'
            'window.innerWidth=1856;window.innerHeight=770;window.__FD=1000/30;'
            f'const SEG={json.dumps(s, ensure_ascii=False)};</script>')
    body = ''
    if film:
        c = film_cfg(film) if s['kind'] == 'film' else cfg(film)
        body = f'<script>const C={json.dumps(c, ensure_ascii=False)};</script><script>{ENGINE}</script>'
    return head + body + '<script src="/drv.js"></script></body></html>'

PROCS, DONE, LOCK = {}, {}, threading.Lock()

class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(V), **k)
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0); body = self.rfile.read(n)
        parts = self.path.strip('/').split('/')
        if parts[0] == 'frame':
            sid = parts[1]
            with LOCK:
                p = PROCS.get(sid)
                if p is None:
                    p = PROCS[sid] = subprocess.Popen(
                        ['ffmpeg', '-v', 'error', '-y', '-f', 'image2pipe', '-framerate', str(FPS), '-c:v', 'png', '-i', '-',
                         '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-tune', 'animation', '-x264-params', 'rc-lookahead=10', '-pix_fmt', 'yuv420p',
                         '-threads', '2', '-r', str(FPS), str(V / 'segs' / f'{sid}.mp4')], stdin=subprocess.PIPE)
            p.stdin.write(body)
        elif parts[0] == 'png':
            (V / 'posters' / f'{parts[1]}.png').write_bytes(body)
        elif parts[0] == 'done':
            sid = parts[1]; p = PROCS.get(sid)
            if p: p.stdin.close(); p.wait()
            DONE[sid] = time.time()
        elif parts[0] == 'log':
            with open(V / 'render.log', 'a') as f: f.write(body.decode('utf-8', 'replace') + '\n')
        self.send_response(204); self.end_headers()

def main():
    want = sys.argv[1:]
    S = segs()
    (V / 'pages').mkdir(exist_ok=True); (V / 'segs').mkdir(exist_ok=True); (V / 'posters').mkdir(exist_ok=True)
    t = 0.0; idx = []
    for s in S:
        if s['kind'] != 'film' and s['id'] in TIMING:
            s['dur'] = TIMING[s['id']]['dur']
            if s['kind'] == 'read': s['mt'], s['tl'] = TIMING['read']['mt'], TIMING['read']['tl']
            if s['kind'] == 'chart':                     # draw lines while lines 2-3 are spoken
                cs = [o for _, o in TIMING[s['id']]['cues']]
                s['d0'], s['d1'], s['dl'] = cs[1], cs[3], cs[3]
        (V / 'pages' / f"{s['id']}.html").write_text(page(s))
        d = film_dur(film_cfg(s['cfg'])) if s['kind'] == 'film' else s['dur']
        idx.append(dict(id=s['id'], start=round(t, 2), dur=round(d, 2))); t += int(d * FPS) / FPS
    (V / 'index.json').write_text(json.dumps(idx, indent=1)); print('total', round(t, 1), 's')
    todo = [s['id'] for s in S if not want or s['id'] in want]
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    running = {}
    def launch(sid):
        ud = V / 'ud' / sid; shutil.rmtree(ud, ignore_errors=True)
        return subprocess.Popen(['google-chrome', '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
            '--force-device-scale-factor=1', '--window-size=1920,1080', f'--user-data-dir={ud}', '--no-first-run',
            '--disable-extensions', '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
            '--disable-backgrounding-occluded-windows', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
            '--remote-debugging-port=0', *(['--enable-logging=stderr', '--v=0'] if os.environ.get('RDEBUG') else []),
            f'http://127.0.0.1:{PORT}/pages/{sid}.html'],
            stdout=subprocess.DEVNULL,
            stderr=open(V / f'chrome_{sid}.log', 'w') if os.environ.get('RDEBUG') else subprocess.DEVNULL)
    queue = list(todo); t0 = time.time()
    while queue or running:
        while queue and len(running) < 3:
            sid = queue.pop(0); running[sid] = launch(sid)
        for sid in list(running):
            if sid in DONE:
                running[sid].terminate(); running[sid].wait(); del running[sid]
                print(f'{sid} done at {time.time() - t0:.0f}s', flush=True)
        time.sleep(1)
        if time.time() - t0 > 3000: raise SystemExit('timeout')
    srv.shutdown()
    if not want:
        lst = V / 'segs' / 'list.txt'
        lst.write_text(''.join(f"file '{s['id']}.mp4'\n" for s in S))
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(lst), '-c', 'copy',
                        '-movflags', '+faststart', str(V / 'demo.mp4')], check=True)
        print('demo.mp4 written')

if __name__ == '__main__':
    main()
