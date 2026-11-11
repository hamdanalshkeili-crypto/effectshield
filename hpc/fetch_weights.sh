#!/bin/bash
# Download the pinned weights ONCE into $HF_HOME (inside our folder on the shared quota).
# CPU and network only, no GPU. Refuses when the download would not fit the quota.
#   VARIANT=fp8 NEED_MB=31000 bash hpc/fetch_weights.sh
# NEED_MB = repo size from the Hugging Face API (FP8: 30.9 GB, BF16: 55.6 GB on 11 Nov 2026;
# neither repo has export folders, so nothing is excluded).
set -euo pipefail
cd "$(dirname "$0")/.."
source hpc/env.sh
source hpc/vllm_lib.sh
unset HF_HUB_OFFLINE TRANSFORMERS_OFFLINE
: "${NEED_MB:?set NEED_MB to the repo size in MB}"
used=$(quota_used_mb)
free=$((ES_QUOTA_MB - used))
echo "quota: ${used} MB used, ${free} MB free; download needs ${NEED_MB} MB"
if (( free - NEED_MB < ES_QUOTA_MARGIN_MB )); then
  echo "not enough room (margin ${ES_QUOTA_MARGIN_MB} MB): nothing downloaded" >&2; exit 3
fi
mkdir -p "$HF_HOME"
"$VLLM_VENV/bin/hf" download "$MODEL" --revision "$REVISION"
echo "weights for $MODEL @ $REVISION in $HF_HOME"; du -sm "$HF_HOME"; echo "quota used: $(quota_used_mb) MB"
