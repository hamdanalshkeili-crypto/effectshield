# shellcheck shell=bash
# Helpers for hpc/*.sbatch: start vLLM in Apptainer on this node (localhost only), wait until
# it serves, record its version, sample GPU memory, stop it. Written by the AI agent; the
# vLLM flags were checked against docs.vllm.ai on 7 Oct 2026 (see hpc/README.md); the
# Apptainer and SLURM parts are untested (no HPC access yet).

es_log_dir() {
  ES_JOB_LOG="$ES_LOGS/${SLURM_JOB_ID:-local}"
  mkdir -p "$ES_JOB_LOG"
  export ES_JOB_LOG
}

start_vllm() {
  local args=(
    serve "$MODEL"
    --revision "$REVISION"
    --served-model-name "$SERVED_NAME"
    --host 127.0.0.1 --port "$PORT"
    --tensor-parallel-size "$TP_SIZE"
    --max-model-len "$MAX_MODEL_LEN"
    --gpu-memory-utilization "$GPU_MEM_UTIL"
    --seed 0
    --generation-config vllm
    --enable-auto-tool-choice --tool-call-parser "$TOOL_PARSER"
    --reasoning-parser "$REASONING_PARSER"
    --default-chat-template-kwargs "{\"enable_thinking\": ${THINKING_DEFAULT}}"
    --enable-prefix-caching
    --enable-prompt-tokens-details
    "${QUANT_ARGS[@]}"
  )
  # shellcheck disable=SC2206
  local extra=($EXTRA_VLLM_ARGS)
  echo "vllm ${args[*]} ${extra[*]}" > "$ES_JOB_LOG/vllm_cmd.txt"
  # Apptainer passes the host environment (HF_HOME, HF_HUB_OFFLINE) into the container by
  # default and shares the host /dev/shm (to verify on KU's Apptainer configuration).
  "$ES_APPTAINER" exec --nv \
    --bind "$HF_HOME:$HF_HOME" \
    "$VLLM_SIF" vllm "${args[@]}" "${extra[@]}" > "$ES_JOB_LOG/vllm.log" 2>&1 &
  VLLM_PID=$!
  export VLLM_PID
  echo "vLLM pid $VLLM_PID on 127.0.0.1:$PORT ($MODEL @ $REVISION, variant $VARIANT)"
}

wait_for_vllm() {  # $1 = timeout seconds (model load can take minutes)
  local timeout=${1:-1800} t=0
  until curl -sf "http://127.0.0.1:${PORT}/v1/models" > "$ES_JOB_LOG/models.json"; do
    if ! kill -0 "$VLLM_PID" 2>/dev/null; then
      echo "vLLM exited during startup; see $ES_JOB_LOG/vllm.log" >&2; return 1
    fi
    if (( t >= timeout )); then echo "vLLM not ready after ${timeout}s" >&2; return 1; fi
    sleep 10; t=$((t + 10))
  done
  curl -sf "http://127.0.0.1:${PORT}/version" > "$ES_JOB_LOG/vllm_version.json" || true
  echo "vLLM ready after ~${t}s"
}

start_gpu_monitor() {  # nvidia-smi every 30 s (05 §4.4: peak GPU memory)
  nvidia-smi --query-gpu=timestamp,index,name,memory.used,memory.total,utilization.gpu \
    --format=csv,nounits -l 30 > "$ES_JOB_LOG/nvidia_smi.csv" 2>/dev/null &
  GPU_MON_PID=$!
  export GPU_MON_PID
}

stop_all() {
  [[ -n "${GPU_MON_PID:-}" ]] && kill "$GPU_MON_PID" 2>/dev/null
  if [[ -n "${VLLM_PID:-}" ]]; then
    kill "$VLLM_PID" 2>/dev/null
    wait "$VLLM_PID" 2>/dev/null
  fi
  # job-level accounting (no-op off SLURM); rerun later from a login node for final values
  (cd "$ES_REPO" && "$UV" run --frozen python scripts/sacct_export.py \
      "$ES_JOB_LOG/sacct.psv") || true
}
