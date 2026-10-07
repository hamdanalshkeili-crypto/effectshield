#!/bin/bash
# Download the pinned weights ONCE on a login node (compute nodes may have no internet, Q15)
# into $HF_HOME on project storage, and pull the vLLM container image. Written by the AI
# agent; untested on KU HPC. Commands to verify there: `hf download` (huggingface_hub >= 0.34;
# older: `huggingface-cli download`), `apptainer pull`.
#   VARIANT=bf16 bash hpc/fetch_weights.sh
set -euo pipefail
cd "$(dirname "$0")/.."
source hpc/env.sh
unset HF_HUB_OFFLINE TRANSFORMERS_OFFLINE
mkdir -p "$HF_HOME" "$(dirname "$VLLM_SIF")"
if [[ "$REVISION" == "TBD" || "$VLLM_IMAGE_TAG" == "TBD" ]]; then
  echo "set FP8_REVISION / VLLM_IMAGE_TAG first (see hpc/README.md)" >&2; exit 2
fi
if [[ ! -f "$VLLM_SIF" ]]; then
  "$ES_APPTAINER" pull "$VLLM_SIF" "docker://vllm/vllm-openai:${VLLM_IMAGE_TAG}"
fi
# use the container's huggingface_hub so no extra install is needed on the login node
"$ES_APPTAINER" exec --bind "$HF_HOME:$HF_HOME" "$VLLM_SIF" \
  hf download "$MODEL" --revision "$REVISION"
echo "weights for $MODEL @ $REVISION in $HF_HOME"
