#!/usr/bin/env bash
# Build the COSC 723 final ZIP (instructor's 11 Dec instructions). Written by the AI agent.
#   bash scripts/make_submission.sh "<access statement>" "<evidence statement>"
# Run it in a FRESH clone of GitHub: local branches in old agent worktrees may still hold the
# pre-14-Dec history (with personal data), and the bundle takes every ref (--all).
# The ZIP holds the files at its top level (no wrapping folder).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ -z "$(git status --porcelain)" ] || { echo "working tree not clean" >&2; exit 1; }
NAME=EffectShield_AlShkeili_Alremeithi_AlBokisha
OUT=dist/COSC723_Final_$NAME
rm -rf "$OUT" && mkdir -p "$OUT/report"
git bundle create "$OUT/project.bundle" --all
git bundle verify "$OUT/project.bundle" >/dev/null
HEAD=$(git rev-parse HEAD)
sed -e "s|@HEAD@|$HEAD|" -e "s|@ACCESS@|${1:?access statement}|" -e "s|@EVIDENCE@|${2:-none}|" \
  submission/submission_template.txt > "$OUT/submission.txt"
cp docs/EffectShield_Research_Contract.pdf "$OUT/"
cp plan/status/EffectShield_Requirements_Status.pdf "$OUT/"
cp "submission/COSC723_P3_$NAME.pdf" "$OUT/"
cp "submission/COSC723_Demo_$NAME.mp4" "$OUT/"
cp report/main.pdf report/main.tex report/refs.bib "$OUT/report/"
cp -r report/figures "$OUT/report/"
cp AI_USE.md "$OUT/"
(cd "$OUT" && rm -f "../COSC723_Final_$NAME.zip" && zip -qr "../COSC723_Final_$NAME.zip" .)
ls -l "dist/COSC723_Final_$NAME.zip"; echo "HEAD $HEAD"
