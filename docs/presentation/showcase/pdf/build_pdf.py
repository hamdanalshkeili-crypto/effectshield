"""Build a print PDF of the showcase deck: one 1920x1080 page per slide, films replaced by 2x stills.

    python3 build_pdf.py [--png]     # writes pdf/pages/*.html, pdf/out/*.pdf, pdf/EffectShield_slides.pdf
"""
import json, re, subprocess, sys, threading, functools
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

S = Path(__file__).resolve().parents[1]
ROOT = S / 'project' if (S / 'project').is_dir() else S / 'showcase' / 'project'
V, P = S / 'video', S / 'pdf'
PORT = 8792
deck = json.loads((ROOT / 'deck.json').read_text())
css = (ROOT / 'deck.css').read_text()
idx = {s['id']: s for s in json.loads((V / 'index.json').read_text())}
POSTER = {'film1': 'take1', 'take2': 'take2', 'take3': 'take3', 'take4': 'take4', 'take5': 'take5', 'take6': 'take6',
          'lockA': 'lockA', 'lockB': 'lockB'}
MINUTE = {'take1': 110, 'take2': 20, 'take3': 20, 'take4': 59, 'take5': 59, 'take6': 67, 'lockA': 25, 'lockB': 24}

def mmss(t):
    t = int(t); return f'{t // 60}:{t % 60:02d}'

base = """* { margin: 0; print-color-adjust: exact !important; -webkit-print-color-adjust: exact !important }
@page { size: 1920px 1080px; margin: 0 }
html, body { width: 1920px; height: 1080px; margin: 0; overflow: hidden; background: #0B1220 }
body { font: 32px/1.2 sans-serif }
body > section { width: 1920px !important; height: 1080px !important; overflow: hidden !important; box-sizing: border-box !important; position: relative; isolation: isolate }
section[hidden], aside, noscript { display: none !important }
h1 { font-size: 96px; font-weight: 600 } h2 { font-size: 64px; font-weight: 600 } h3 { font-size: 44px; font-weight: 600 }
p, li, h1, h2, h3, td, th { overflow-wrap: break-word; text-wrap: pretty }
table { width: 100%; border-collapse: separate; border-spacing: 0; border: solid #0003; border-width: 2px 0 0 2px }
th, td { padding: .35em .6em; text-align: left; border: solid #0003; border-width: 0 2px 2px 0 }
x-shape, x-icon, x-embed { display: block }
section > svg:first-child { z-index: -1 } .grow1 { min-height: 0 }
img.poster { position: absolute; object-fit: contain; border-radius: 6px }
"""
ICONS = {  # stroke icons (24x24), drawn for the print version
    'Search': '<circle cx="11" cy="11" r="7"/><path d="m20.5 20.5-4.2-4.2"/>',
    'Clock': '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.8 2.2"/>',
    'Verified': '<path d="M12 2.5l2.4 1.8 3-.2.9 2.9 2.5 1.7-1 2.8 1 2.8-2.5 1.7-.9 2.9-3-.2L12 21.5l-2.4-1.8-3 .2-.9-2.9-2.5-1.7 1-2.8-1-2.8 2.5-1.7.9-2.9 3 .2z"/><path d="m8.6 12.2 2.4 2.4 4.6-4.8"/>',
}
SHIM = """<script>
document.querySelectorAll('x-icon').forEach(e => {
  const d = ICONS[e.getAttribute('name')] || '';
  e.innerHTML = '<svg viewBox="0 0 24 24" width="100%" height="100%" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + d + '</svg>';
});
document.querySelectorAll('x-connector').forEach(c => {
  const cs = getComputedStyle(c), col = cs.color, w = parseFloat(cs.borderTopWidth) || 3, g = k => +c.getAttribute(k);
  const x1 = g('x1'), y1 = g('y1'), x2 = g('x2'), y2 = g('y2'), r = c.getAttribute('route'), head = c.getAttribute('head') !== 'none';
  let pts = r === 'vh' ? [[x1, y1], [x1, y2], [x2, y2]] : r === 'hv' ? [[x1, y1], [x2, y1], [x2, y2]] : [[x1, y1], [x2, y2]];
  let tri = '';
  if (head) {
    const [ax, ay] = pts[pts.length - 2], [bx, by] = pts[pts.length - 1], L = Math.hypot(bx - ax, by - ay) || 1, ux = (bx - ax) / L, uy = (by - ay) / L;
    const hl = 8 + w * 3, hw = 4 + w * 1.6;
    pts[pts.length - 1] = [bx - ux * hl * 0.8, by - uy * hl * 0.8];
    tri = `<path d="M${bx} ${by} L${bx - ux * hl - uy * hw} ${by - uy * hl + ux * hw} L${bx - ux * hl + uy * hw} ${by - uy * hl - ux * hw} Z" fill="${col}"/>`;
  }
  const svg = `<svg style="position:absolute;left:0;top:0;overflow:visible;pointer-events:none" width="1" height="1"><path d="M${pts.map(p => p.join(' ')).join(' L')}" fill="none" stroke="${col}" stroke-width="${w}" stroke-linejoin="round"/>${tri}</svg>`;
  c.insertAdjacentHTML('afterend', svg); c.remove();
});
</script>"""

def build():
    (P / 'pages').mkdir(parents=True, exist_ok=True); (P / 'out').mkdir(exist_ok=True)
    pages = []
    for i, sid in enumerate(deck['order'], 1):
        html = (ROOT / f'slides/{sid}.html').read_text()
        if sid in POSTER:
            pid = POSTER[sid]
            html = re.sub(r'<x-embed style="([^"]*)">.*?</x-embed>',
                          lambda m: f'<img class="poster" src="/video/posters/{pid}.jpg" style="{m.group(1)}" alt="Still from the film">',
                          html, flags=re.S)
            when = f'still at minute {MINUTE[pid]} · full film at {mmss(idx[pid]["start"])} in the demo video'
            foot = (f'Scenario F13 · scripted persistent AI · still at minute {MINUTE[pid]} · demo video {mmss(idx[pid]["start"])}'
                    if sid.startswith('lock') else ('Scenario F09 · ' if sid.startswith('take') else '') + when)
            html, k = re.subn(r'(<p class="foot-l"[^>]*>)[^<]*(</p>)', lambda m: m.group(1) + foot[0].upper() + foot[1:] + m.group(2), html)
            assert k == 1, sid
        if sid == 'cover':
            a = 'Self-running deck · press → or click to advance · 25 slides, about 15 min, then backup'
            assert a in html
            html = html.replace(a, '25 slides plus backup · the films play in the demo video that comes with this PDF')
        assert '<x-embed' not in html, sid
        # print the end state: drop one-shot reveal animations (none of them freezes)
        html = re.sub(r'<animate attributeName="(?:width|opacity|stroke-dashoffset)"[^>]*/>', '', html)
        page = (f'<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/video/fonts/fonts.css">'
                f'<style>{base}</style><style>{css}</style>'
                f'<style>body{{counter-reset: page {i - 1}}} .r,.f,.grow,.zoom,.n{{animation:none!important}}</style>'
                f'<script>const ICONS={json.dumps(ICONS)};</script></head><body>{html}{SHIM}</body></html>')
        name = f'{i:02d}_{sid}'
        (P / 'pages' / f'{name}.html').write_text(page); pages.append(name)
    return pages

def chrome(args, url):
    subprocess.run(['google-chrome', '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
                    '--window-size=1920,1080', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
                    '--virtual-time-budget=9000', *args, url],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)

def main():
    pages = build()
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), functools.partial(SimpleHTTPRequestHandler, directory=str(S)))
    srv.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    only = [a for a in sys.argv[1:] if not a.startswith('--')]
    from concurrent.futures import ThreadPoolExecutor
    def one(n):
        url = f'http://127.0.0.1:{PORT}/pdf/pages/{n}.html'
        if '--png' in sys.argv:
            chrome([f'--screenshot={P / "out" / (n + ".png")}'], url)
        chrome([f'--print-to-pdf={P / "out" / (n + ".pdf")}', '--no-pdf-header-footer'], url)
        return n
    todo = [n for n in pages if not only or any(o in n for o in only)]
    with ThreadPoolExecutor(2) as ex:
        for n in ex.map(one, todo): print(n, flush=True)
    srv.shutdown()
    if not only:
        subprocess.run(['pdfunite', *[str(P / 'out' / f'{n}.pdf') for n in pages], str(P / 'EffectShield_slides.pdf')], check=True)
        print('pdf written')

if __name__ == '__main__':
    main()
