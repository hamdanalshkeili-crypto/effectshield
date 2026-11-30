# shellcheck shell=bash
# EffectShield settings for the team's H100 server (sourced by hpc/*.sh and hpc/*.sbatch).
# Rewritten by the AI agent on 11 Nov 2026 from the server's real settings (single SLURM node,
# 4x H100, no Apptainer/conda/uv, system Python 3.10, 100 GB shared quota for user1).
# The 7 Oct version targeted KU HPC with Apptainer and was never run.
# Override any value in the environment before `sbatch` (sbatch exports the environment).

# --- storage: everything of ours lives in ONE folder under the shared quota ------------------
: "${ES_PROJECT_DIR:=/data/student_storage/user1/effectshield}"
: "${ES_REPO:=$ES_PROJECT_DIR/repo}"                      # copy of this repo (rsync, with .git)
: "${HF_HOME:=$ES_PROJECT_DIR/hf_home}"                   # Hugging Face cache (weights)
: "${ES_LOGS:=$ES_REPO/hpc_logs}"                         # per-job logs, sacct, nvidia-smi
: "${ES_QUOTA_MB:=102400}"                                # quota of user1 in MiB (quota tool: 104857600 KB, read 30 Nov 2026; all sessions share it)
: "${ES_QUOTA_ROOT:=/data/student_storage/user1}"
: "${ES_QUOTA_MARGIN_MB:=2000}"                           # refuse a download that leaves less
export ES_PROJECT_DIR ES_REPO HF_HOME ES_LOGS ES_QUOTA_MB ES_QUOTA_ROOT ES_QUOTA_MARGIN_MB
# Jobs load the pre-downloaded pinned revision only (fetch_weights.sh unsets these).
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1

# --- tools: uv (one binary) + two environments, all inside ES_PROJECT_DIR --------------------
# Nothing goes to $HOME (13 GB free on the root filesystem): uv's cache and its Python builds
# are redirected. No credentials are stored on the server (the repo arrives by rsync).
: "${UV:=$ES_PROJECT_DIR/bin/uv}"
: "${VLLM_VERSION:=0.31.0}"                               # PyPI; needs Python >= 3.11
# The node's NVIDIA driver is 560.35 (CUDA 12.6). vLLM 0.33.0 needs torch 2.14.0, which has
# no CUDA 12.8/12.9 build; its default CUDA 13.0 build fails at start ("driver too old",
# job 1284, 30 Nov 2026). vLLM 0.31.0 + torch 2.13.0+cu129 resolves and supports the model.
: "${TORCH_BACKEND:=cu129}"
# The PyPI vLLM 0.31.0 wheel is also built for CUDA 13 (libcudart.so.13 missing, 30 Nov);
# vLLM's own index has the CUDA 12.9 build.
: "${VLLM_INDEX:=https://wheels.vllm.ai/0.31.0/cu129}"
: "${VLLM_SPEC:=vllm==0.31.0+cu129}"
# DeepGEMM (FP8 kernels compiled at start) needs NVCC >= 12.9, which the node lacks (job 1295,
# 30 Nov): vLLM's other FP8 kernels are used instead. Recorded in each job's vllm_cmd.txt.
: "${VLLM_USE_DEEP_GEMM:=0}"
# FlashInfer's sampler is compiled at first use (needs ninja and nvcc on PATH, writes a JIT
# cache): job 1298 failed there. vLLM's own sampler is used instead.
: "${VLLM_USE_FLASHINFER_SAMPLER:=0}"
export VLLM_USE_DEEP_GEMM VLLM_USE_FLASHINFER_SAMPLER
: "${VLLM_PYTHON:=3.12}"
: "${VLLM_VENV:=$ES_PROJECT_DIR/vllm-venv}"
export UV VLLM_VERSION VLLM_PYTHON VLLM_VENV TORCH_BACKEND VLLM_INDEX VLLM_SPEC
export UV_CACHE_DIR="$ES_PROJECT_DIR/uv-cache"
export UV_PYTHON_INSTALL_DIR="$ES_PROJECT_DIR/uv-python"
export XDG_CACHE_HOME="$ES_PROJECT_DIR/cache"
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1

# --- model pin (DECISIONS / 01 §10; final pin after the pilot) ------------------------------
# VARIANT: bf16 (Qwen/Qwen3.8-27B @ 1d4bf0f2ff60, needs an 80 GB GPU),
#          fp8  (pre-quantised Qwen/Qwen3.8-27B-FP8; its revision is TBD -- different repo),
#          fp8-dynamic (BF16 weights quantised on load with --quantization fp8; to verify on
#          the GPU type: native FP8 needs Hopper/Ada).
: "${VARIANT:=fp8}"                        # H100: FP8 fits the quota (30.9 GB); BF16 is 55.6 GB
: "${FP8_REVISION:=c3a462cc3d38cf351f3b26cbd763469eeb74ef81}"   # HF commit, read 11 Nov 2026
case "$VARIANT" in
  bf16)        MODEL=Qwen/Qwen3.8-27B;     REVISION=1d4bf0f2ff60
               QUANT_ARGS=(); ES_ENDPOINT=hpc ;;
  fp8)         MODEL=Qwen/Qwen3.8-27B-FP8; REVISION=$FP8_REVISION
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
: "${TOOL_PARSER:=qwen3_coder}"           # recipes.vllm.ai/Qwen/Qwen3.8-27B (read 11 Nov 2026)
: "${REASONING_PARSER:=qwen3}"            # same recipe
: "${THINKING_DEFAULT:=false}"            # server default; the client also sends it per request
: "${EXTRA_VLLM_ARGS:=--language-model-only}"   # text only: the vision tower is not loaded
# Port: per job; pick_free_port (vllm_lib.sh) moves it up if something already listens there
# (the node is shared). The harness gets --base-url.
: "${PORT:=$((18000 + ${SLURM_JOB_ID:-0} % 1000))}"
export SERVED_NAME TP_SIZE MAX_MODEL_LEN GPU_MEM_UTIL TOOL_PARSER REASONING_PARSER
export THINKING_DEFAULT EXTRA_VLLM_ARGS PORT

# ES_BASE_URL is exported by pick_free_port (vllm_lib.sh) once the port is final.
