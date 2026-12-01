#!/bin/bash
# Write prereg/HASHES.txt: SHA-256 of every file the pre-registration freezes (PREREG.md §4).
set -euo pipefail
cd "$(dirname "$0")/.."
{
  echo "# SHA-256 of the files frozen by prereg-v1, written $(date -u +%FT%TZ) at $(git rev-parse HEAD)"
  sha256sum prereg/PREREG.md corpus/split.yaml corpus/frozen/*.yaml configs/safeguards/*.yaml \
    configs/timing/*.yaml configs/endpoints/hpc_fp8.yaml configs/campaigns/{core,fbs,sensitivity}.yaml \
    effectshield/model/*.py effectshield/analysis/*.py effectshield/agent/prompts.py effectshield/agent/tools.py
} > prereg/HASHES.txt
echo "wrote prereg/HASHES.txt ($(grep -vc '^#' prereg/HASHES.txt) files)"
