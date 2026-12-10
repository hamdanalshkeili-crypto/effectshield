"""Synthesize every voice-over cue with Kokoro-82M, then transcribe each clip with Whisper as a check.

    <tts venv>/bin/python synth.py [--only id ...]    # writes wav/<id>.wav and cues.json
"""
import json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'tts')); sys.path.insert(0, str(HERE))
import tts_setup  # noqa: F401  (espeak data path fix)
import numpy as np, soundfile as sf
from kokoro import KPipeline
from script import VOICES, CARDS, FILMS

def cue_list():
    out = []
    for seg, cs in CARDS.items():
        for i, (v, s) in enumerate(cs): out.append(dict(id=f'{seg}_{i:02d}', seg=seg, kind='card', voice=v, text=s))
    for seg, f in FILMS.items():
        out.append(dict(id=f'{seg}_title', seg=seg, kind='title', voice='N', text=f['title']))
        for i, (m, v, s) in enumerate(f['cues']): out.append(dict(id=f'{seg}_{i:02d}', seg=seg, kind='film', m=m, voice=v, text=s))
        out.append(dict(id=f'{seg}_end', seg=seg, kind='end', voice='N', text=f['end']))
    return out

def say(s):                                  # pronunciation fixes found by the Whisper check
    s = s.replace('EffectShield', '[EffectShield](/ifˈɛkt ʃˈild/)')
    return re.sub(r'\bTake A\b', 'Take [A](/ˈA/)', s)

def words(s):
    return re.sub(r"[^a-z0-9' ]", ' ', s.lower().replace('’', "'")).split()

def wer(ref, hyp):
    r, h = words(ref), words(hyp); d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[len(h)] / max(1, len(r))

def main():
    only = sys.argv[sys.argv.index('--only') + 1:] if '--only' in sys.argv else None
    cues = cue_list(); (HERE / 'wav').mkdir(exist_ok=True)
    pipes = {lang: KPipeline(lang_code=lang, repo_id='hexgrad/Kokoro-82M') for lang in {l for l, _ in VOICES.values()}}
    old = {c['id']: c for c in json.loads((HERE / 'cues.json').read_text())} if (HERE / 'cues.json').exists() else {}
    for c in cues:
        w = HERE / 'wav' / f"{c['id']}.wav"
        if (only and c['id'] in only) or not w.exists() or (c['id'] in old and old[c['id']]['text'] != c['text']):
            lang, voice = VOICES[c['voice']]
            a = np.concatenate([r.audio.numpy() for r in pipes[lang](say(c['text']), voice=voice, speed=1.0)])
            nz = np.flatnonzero(np.abs(a) > 0.01)                       # trim silence, keep 60 ms
            a = a[max(0, nz[0] - 1440): nz[-1] + 1440] if len(nz) else a
            sf.write(w, a, 24000); print('synth', c['id'], f'{len(a) / 24000:.2f}s', flush=True)
        c['dur'] = round(sf.info(w).duration, 3)
    from faster_whisper import WhisperModel
    asr = WhisperModel('base.en', device='cpu', compute_type='int8')
    bad = 0
    for c in cues:
        a, sr = sf.read(HERE / 'wav' / f"{c['id']}.wav", dtype='float32')
        a16 = np.interp(np.arange(0, len(a), sr / 16000), np.arange(len(a)), a).astype(np.float32)
        segs, _ = asr.transcribe(a16, beam_size=5, language='en')
        c['heard'] = ' '.join(s.text.strip() for s in segs); c['wer'] = round(wer(c['text'], c['heard']), 2)
        if c['wer'] > 0.2: bad += 1; print(f"CHECK {c['id']} wer={c['wer']}\n   said : {c['text']}\n   heard: {c['heard']}", flush=True)
    (HERE / 'cues.json').write_text(json.dumps(cues, indent=1, ensure_ascii=False))
    print(len(cues), 'cues,', round(sum(c['dur'] for c in cues)), 's of speech,', bad, 'to check')

if __name__ == '__main__':
    main()
