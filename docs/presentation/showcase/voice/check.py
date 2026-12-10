"""Score the Whisper transcripts against the script, with numbers and hyphens normalized."""
import json, re
W = {'zero':0,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10,'eleven':11,'twelve':12,
     'thirteen':13,'fourteen':14,'fifteen':15,'sixteen':16,'seventeen':17,'eighteen':18,'nineteen':19,'twenty':20,'thirty':30,
     'forty':40,'fifty':50,'sixty':60,'seventy':70,'eighty':80,'ninety':90}
def norm(s):
    s = s.lower().replace('’', "'").replace('re-check', 'recheck').replace('effectshield', 'effect shield').replace('-', ' ')
    s = re.sub(r'(\d+)\.(\d+)', lambda m: m.group(1) + ' point ' + ' '.join(m.group(2)), s)
    toks = re.sub(r"[^a-z0-9' ]", ' ', s).split(); out = []; i = 0
    while i < len(toks):
        t = toks[i]
        if t in W:
            v = W[t]
            if v >= 20 and i + 1 < len(toks) and toks[i + 1] in W and W[toks[i + 1]] < 10: v += W[toks[i + 1]]; i += 1
            t = str(v)
        out.append(t); i += 1
    return out
def wer(r, h):
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1): p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[len(h)] / max(1, len(r))
cs = json.load(open('cues.json')); flagged = 0
for c in cs:
    w = wer(norm(c['text']), norm(c['heard']))
    if w > 0.08: flagged += 1; print(f"{c['id']:12s} {c['voice']:2s} {w:.2f} | {c['text']}\n{'':19s}| {c['heard']}")
print(len(cs), 'cues;', flagged, 'differ from the script after normalizing numbers')
