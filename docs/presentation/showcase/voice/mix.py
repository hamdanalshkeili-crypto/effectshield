"""Mix the voice-over track and mux it with the rendered video.

    <tts venv>/bin/python mix.py <video.mp4> <out.mp4> [crf] [scale]
Reads cues.json, timing.json and ../video/index.json; writes voice.wav and the muxed video.
"""
import json, subprocess, sys
from pathlib import Path
import numpy as np, soundfile as sf
HERE = Path(__file__).resolve().parent
SR = 24000

def speaker(a, lo=280.0, hi=3800.0):          # small-device sound for the AI assistant and the rule panel
    n = len(a); f = np.fft.rfftfreq(n, 1 / SR); A = np.fft.rfft(a)
    g = 1 / np.sqrt(1 + (lo / np.maximum(f, 1)) ** 4) / np.sqrt(1 + (f / hi) ** 4)
    return (np.fft.irfft(A * g, n) * 1.25).astype(np.float32)

def main():
    src, dst = sys.argv[1], sys.argv[2]
    crf = sys.argv[3] if len(sys.argv) > 3 else None
    scale = sys.argv[4] if len(sys.argv) > 4 else None
    cues = {c['id']: c for c in json.loads((HERE / 'cues.json').read_text())}
    T = json.loads((HERE / 'timing.json').read_text())
    idx = {s['id']: s for s in json.loads((HERE.parent / 'video' / 'index.json').read_text())}
    total = max(s['start'] + s['dur'] for s in idx.values()) + 1
    mix = np.zeros(int(total * SR), np.float32); last_end = {}
    for seg, t in T.items():
        for cid, off in t['cues']:
            a, sr = sf.read(HERE / 'wav' / f'{cid}.wav', dtype='float32'); assert sr == SR
            if cues[cid]['voice'] in ('AI', 'R'): a = speaker(a)
            i = int(round((idx[seg]['start'] + off) * SR))
            assert i >= last_end.get(seg, 0) - int(0.05 * SR), f'overlap at {cid}'
            mix[i:i + len(a)] += a; last_end[seg] = i + len(a)
            assert (i + len(a)) / SR <= idx[seg]['start'] + idx[seg]['dur'] + 0.05, f'{cid} runs past its segment'
    peak = float(np.max(np.abs(mix))); print('peak', round(peak, 3), 'speech-covered', round(float(np.mean(np.abs(mix) > 0.01)), 2))
    sf.write(HERE / 'voice.wav', mix / max(peak, 1e-6) * 0.89, SR, subtype='PCM_16')
    v = ['-c:v', 'copy'] if crf is None else ['-c:v', 'libx264', '-preset', 'medium', '-crf', crf, '-tune', 'animation',
                                              '-x264-params', 'rc-lookahead=10', '-threads', '3', '-pix_fmt', 'yuv420p']
    if scale: v[0:0] = ['-vf', f'scale={scale}:flags=lanczos']
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-i', str(HERE / 'voice.wav'), '-map', '0:v', '-map', '1:a', *v,
                    '-af', 'loudnorm=I=-16:TP=-1.5:LRA=11', '-c:a', 'aac', '-b:a', '96k', '-ac', '1', '-ar', '48000',
                    '-shortest', '-movflags', '+faststart', dst], check=True)
    print('wrote', dst)

if __name__ == '__main__':
    main()
