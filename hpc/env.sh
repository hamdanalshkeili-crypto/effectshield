# shellcheck shell=bash
# EffectShield HPC settings (sourced by hpc/*.sbatch). Written by the AI agent on 7 Oct 2026
# BEFORE any access to KU HPC: every value marked TBD is a placeholder until Q15 is answered
# (scheduler, partition, account, GPU type, storage paths, Apptainer, internet on nodes).
# Override any of these in the environment before `sbatch` (sbatch exports the environment).

# --- storage (TBD: KU project storage path; weights 30-60 GB per variant, Q8/Q15) ----------
: "${ES_PROJECT_DIR:=$HOME/effectshield_project}"        # TBD project storage
: "${ES_REPO:=$ES_PROJECT_DIR/effectshield}"              # git clone of this repo
: "${HF_HOME:=$ES_PROJECT_DIR/hf_home}"                   # Hugging Face cache (weights)
: "${ES_LOGS:=$ES_REPO/hpc_logs}"                         # per-job logs, sacct, nvidia-smi
export ES_PROJECT_DIR ES_REPO HF_HOME ES_LOGS
export HF_HUB_OFFLINE=1          # compute nodes load the pre-downloaded pinned revision only
export TRANSFORMERS_OFFLINE=1

# --- container (TBD: Apptainer availability/module name on KU HPC) --------------------------
: "${ES_APPTAINER:=apptainer}"                            # or `singularity` (to verify)
: "${VLLM_IMAGE_TAG:=TBD}"                                # vllm/vllm-openai tag, pinned (P1)
: "${VLLM_SIF:=$ES_PROJECT_DIR/containers/vllm-openai_${VLLM_IMAGE_TAG}.sif}"
export ES_APPTAINER VLLM_IMAGE_TAG VLLM_SIF

# --- model pin (DECISIONS / 01 §10; final pin after the pilot) ------------------------------
# VARIANT: bf16 (Qwen/Qwen3.8-27B @ 1d4bf0f2ff60, needs an 80 GB GPU),
#          fp8  (pre-quantised Qwen/Qwen3.8-27B-FP8; its revision is TBD -- different repo),
#          fp8-dynamic (BF16 weights quantised on load with --quantization fp8; to verify on
#          the GPU type: native FP8 needs Hopper/Ada).
: "${VARIANT:=bf16}"
case "$VARIANT" in
  bf16)        MODEL=Qwen/Qwen3.8-27B;     REVISION=1d4bf0f2ff60
               QUANT_ARGS=(); ES_ENDPOINT=hpc ;;
  fp8)         MODEL=Qwen/Qwen3.8-27B-FP8; REVISION=${FP8_REVISION:-TBD}
               QUANT_ARGS=(); ES_ENDPOINT=hpc_fp8 ;;
  fp8-dynamic) MODEL=Qwen/Qwen3.8-27B;     REVISION=1d4bf0f2ff60
               QUANT_ARGS=(--quantization fp8); ES_ENDPOINT=hpc_fp8_dynamic ;;
  *) echo "unknown VARIANT=$VARIANT" >&2; return 1 2>/dev/null || exit 1 ;;
esac
export MODEL REVISION VARIANT ES_ENDPOINT   # ES_ENDPOINT = configs/endpoints/<name>.yaml

# --- server --------------------------------------------------------------------------------
: "${SERVED_NAME:=effectshield-llm}"      # = model: in configs/endpoints/hpc.yaml
: "${TP_SIZE:=1}"                         # tensor parallel (GPU-fit ladder rung tp2 -> 2)
: "${MAX_MODEL_LEN:=32768}"
: "${GPU_MEM_UTIL:=0.90}"
: "${TOOL_PARSER:=hermes}"                # vLLM docs: hermes for Qwen2.5/QwQ; Qwen3.8 TO VERIFY
: "${REASONING_PARSER:=qwen3}"            # vLLM docs: qwen3 for Qwen3; Qwen3.8 TO VERIFY
: "${THINKING_DEFAULT:=false}"            # server default; the client also sends it per request
: "${EXTRA_VLLM_ARGS:=}"                  # e.g. "--enable-per-request-metrics" (to verify)
# Port: per job, so two jobs on one node do not collide; the harness gets --base-url.
: "${PORT:=$((8000 + ${SLURM_JOB_ID:-0} % 1000))}"
export SERVED_NAME TP_SIZE MAX_MODEL_LEN GPU_MEM_UTIL TOOL_PARSER REASONING_PARSER
export THINKING_DEFAULT EXTRA_VLLM_ARGS PORT
export ES_BASE_URL="http://127.0.0.1:${PORT}/v1"

# --- harness (TBD: uv on HPC; `uv sync --frozen` once on a login node) ---------------------
: "${UV:=uv}"
export UV
