# Final presentation: "EffectShield: When the Sensors Lie"

Source of the final deck (34 slides), its hand-drawn films, the PDF export and the demo video.
Made by the AI agent in Hamdan's session, 9-10 Dec 2026 (see `AI_USE.md`).

| Output | File |
|---|---|
| Slides as PDF (films shown as stills) | `submission/COSC723_P3_EffectShield_AlShkeili_Alremeithi_AlBokisha.pdf` |
| Demo video, 6 min 33 s, 1080p, silent with subtitles | `submission/COSC723_Demo_EffectShield_AlShkeili_Alremeithi_AlBokisha.mp4` |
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
    python3 video/render.py                 # writes video/demo.mp4 and video/posters/*.png
    for f in video/posters/*.png; do ffmpeg -v error -y -i "$f" -q:v 2 "${f%.png}.jpg"; done
    python3 pdf/build_pdf.py                # writes pdf/EffectShield_slides.pdf
