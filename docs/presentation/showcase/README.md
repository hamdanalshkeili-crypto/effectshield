# Final presentation: "EffectShield: When the Sensors Lie"

Source of the final deck (34 slides), its hand-drawn films, the PDF export and the demo video.
Made by the AI agent in Hamdan's session, 9-10 Dec 2026 (see `AI_USE.md`).

| Output | File |
|---|---|
| Slides as PDF (films shown as stills) | `submission/COSC723_P3_EffectShield_AlShkeili_Alremeithi_AlBokisha.pdf` |
| Demo video, 9 min 22 s, 1080p, narrated (synthetic voices) with subtitles | `submission/COSC723_Demo_EffectShield_AlShkeili_Alremeithi_AlBokisha.mp4` |
| Live deck (films play and loop) | private claude.ai Slides artifact, shared by Hamdan |

## What the films show

Each film replays one logged run of the project's simulator: the true room temperature, the AC
mode and airflow, the fan speed, the presence-sensor reading, when the sensor is frozen, and when
the protection acts. The AI is a scripted agent that follows the attack, so every take faces the
same commands.

- Takes 1-6: attacked scenario F09 (first repeat) with no protection, B1, B2E, B2R, FBS and B3.
- Takes A and B: Extension 2, scenario F13 from the new frozen set, with a scripted agent that keeps
  switching the AC off, against B2R and against B3.

The time axis is compressed and not uniform (the map `K` in each config), so that quiet stretches
pass quickly. Numbers on screen are not compressed.

## Voice-over

The narration and the characters' lines are synthetic speech from Kokoro-82M (open model,
Apache-2.0, run locally on CPU; no text was sent to an outside service). Voices: `af_heart`
narrator, `am_michael` AI assistant, `bf_emma` the protection, `bm_george` the automatic rule (the
AI and the rule are band-limited to sound like small device speakers). The script is
`voice/script.py`; lines spoken by a character repeat its on-screen speech bubble.

The video is timed to the voice: each film's time map is stretched where a line needs more room
(`voice/timing.py`), so every line starts at its simulated minute and ends before the next one.
Each clip was transcribed with Whisper (`base.en`) and compared with the script
(`voice/check.py`; transcripts in `voice/cues.json`). Three pronunciations were fixed that way
("EffectShield", "Take A", one guard line); the remaining differences are transcription quirks
such as "present sensor".

## Layout

- `project/`: the deck as published (`deck.json`, `deck.css`, `slides/*.html`). Film slides embed
  `film/engine.js` with one `film/cfg_*.js`.
- `traces/`: the scripts that rerun the scenarios through the real harness with the scripted
  agent (`film_data.py` for F09 with each guard, `film_f13.py` for the F13 fight, `get_traces.py`
  for the chart paths and the F13 temperature trace) and the JSON they wrote. `film_f09_cfg.json`
  (per-minute AC mode, compressor and fan state per guard) was derived from `film_f09.json` in an
  interactive step that was not saved as a script. `film/mkcfg.py` turns the traces into the eight
  film configs.
- `video/render.py` + `video/drv.js`: render the demo video. Headless Chrome runs the film engine
  on a virtual clock (30 fps); each frame is piped into ffmpeg (H.264). It also writes the 2x stills
  used in the PDF.
- `pdf/build_pdf.py`: prints each slide to a 1920x1080 vector PDF page with Chrome, replaces each
  film with its still, draws the arrows and icons, and joins the pages with `pdfunite`.

## Rebuild

Needs google-chrome, ffmpeg and poppler-utils. Fonts (Patrick Hand, Courier Prime, Inter,
Instrument Serif, JetBrains Mono; SIL Open Font License) are fetched once from Google Fonts into
`video/fonts/` (see `video/fetch_fonts.sh`).

    cd docs/presentation/showcase
    bash video/fetch_fonts.sh
    # voice-over (separate venv: pip install -r voice/requirements.txt, torch from the CPU index)
    <venv>/bin/python voice/synth.py        # writes voice/wav/*.wav and voice/cues.json
    python3 voice/timing.py                 # writes voice/timing.json (read by video/render.py)
    python3 video/render.py                 # writes video/demo.mp4 and video/posters/*.png
    <venv>/bin/python voice/mix.py video/demo.mp4 demo_voice.mp4 27   # adds the voice track
    for f in video/posters/*.png; do ffmpeg -v error -y -i "$f" -q:v 2 "${f%.png}.jpg"; done
    python3 pdf/build_pdf.py                # writes pdf/EffectShield_slides.pdf
