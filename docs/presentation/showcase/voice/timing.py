"""Fit the video timeline to the voice-over: stretch each film's time map where a line needs room,
lengthen cards to their narration, and record when every cue starts.

    python3 timing.py      # reads cues.json and ../film/cfg_*.js, writes timing.json
"""
import json
from pathlib import Path
HERE = Path(__file__).resolve().parent
FILM = HERE.parent / 'film'
BASE = {'intro': 13, 'read': 17.5, 'takes': 12, 'co2': 16, 'ext': 13, 'outro': 16}
GAP, CARD_START, CARD_GAP, CARD_TAIL = 0.45, 0.8, 0.5, 1.6

def cfg(name):
    s = (FILM / f'cfg_{name}.js').read_text()
    return json.loads(s[s.index('{'):s.rindex('}') + 1])

def t_of(K, m):                                  # simulated minute -> seconds (piecewise linear)
    for (t0, m0), (t1, m1) in zip(K, K[1:]):
        if m <= m1: return t0 + (t1 - t0) * (m - m0) / (m1 - m0)
    return K[-1][0]

def film(seg, cues):
    c = cfg(seg); K = c['K']; mend = K[-1][1]
    title = next(q for q in cues if q['kind'] == 'title'); end = next(q for q in cues if q['kind'] == 'end')
    fc = sorted((q for q in cues if q['kind'] == 'film'), key=lambda q: q['m'])
    A = [q['m'] for q in fc]; assert A == sorted(set(A)) and A[-1] < mend, seg
    bounds = A + [mend]
    scale = {}                                   # per anchor interval
    for i, q in enumerate(fc):
        span = t_of(K, bounds[i + 1]) - t_of(K, bounds[i])
        need = q['dur'] + (1.0 if i == len(fc) - 1 else GAP)
        scale[i] = max(1.0, need / span)
    bps = sorted(set([k[1] for k in K] + A))
    def gov(m):                                  # index of the anchor interval containing [m, next)
        idx = [i for i, a in enumerate(A) if a <= m + 1e-9]; return idx[-1] if idx else None
    newK, tn = [[0.0, bps[0]]], 0.0
    for m0, m1 in zip(bps, bps[1:]):
        g = gov(m0); s = scale[g] if g is not None else 1.0
        tn += (t_of(K, m1) - t_of(K, m0)) * s; newK.append([round(tn, 3), m1])
    TT = max(2.8, 0.5 + title['dur'] + 0.6); TE = newK[-1][0]; HO = max(5.0, 0.7 + end['dur'] + 1.2)
    at = [(title['id'], 0.5)] + [(q['id'], round(TT + t_of(newK, q['m']), 3)) for q in fc] + [(end['id'], round(TT + TE + 0.7, 3))]
    return dict(K=newK, tt=round(TT, 3), ho=round(HO, 3), dur=round(TT + TE + HO, 3), cues=at)

def card(seg, cues):
    t, at = CARD_START, []
    for q in cues: at.append((q['id'], round(t, 3))); t += q['dur'] + CARD_GAP
    out = dict(dur=round(max(BASE[seg], t - CARD_GAP + CARD_TAIL), 3), cues=at)
    if seg == 'read':                            # marker i appears with line i+1; closing line last
        out['mt'] = [s for _, s in at[1:-1]]; out['tl'] = at[-1][1]
    return out

def main():
    cues = json.loads((HERE / 'cues.json').read_text())
    by = {}
    for q in cues: by.setdefault(q['seg'], []).append(q)
    T = {seg: (film(seg, qs) if any(q['kind'] == 'film' for q in qs) else card(seg, qs)) for seg, qs in by.items()}
    (HERE / 'timing.json').write_text(json.dumps(T, indent=1))
    for seg, v in T.items(): print(f'{seg:6s} {v["dur"]:6.1f} s')
    print('total', round(sum(v['dur'] for v in T.values()), 1), 's')

if __name__ == '__main__':
    main()
