# shellcheck shell=bash
# Helpers for hpc/*.sbatch: start vLLM (own venv) on this node, bound to localhost on a free
# port, wait until it serves, record its version, sample the assigned GPU, stop it and count
# failed model calls. Written by the AI agent; adapted to the H100 server on 11 Nov 2026.

quota_used_mb() { du -sm "$ES_QUOTA_ROOT" 2>/dev/null | cut -f1; }

require_slurm_gpu() {  # the server rule: GPUs only inside a job, and only the assigned one
  if [[ -z "${SLURM_JOB_ID:-}" || -z "${CUDA_VISIBLE_DEVICES:-}" ]]; then
    echo "refusing to start vLLM outside a SLURM job with an assigned GPU" >&2; return 1
  fi
}

require_idle_gpu() {  # shared node: another process on our assigned GPU makes vLLM fail later
  command -v nvidia-smi >/dev/null 2>&1 || return 0
  local used
  used=$(nvidia-smi -i "${CUDA_VISIBLE_DEVICES%%,*}" --query-gpu=memory.used \
           --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
  if [[ -n "$used" ]] && (( used > ${ES_GPU_BUSY_MIB:-2048} )); then
    echo "assigned GPU ${CUDA_VISIBLE_DEVICES} already has ${used} MiB in use by another" \
         "process: not starting vLLM" >&2
    return 1
  fi
}

pick_free_port() {  # move PORT up until nothing listens on it (shared node)
  local tries=0
  while ss -ltnH 2>/dev/null | awk '{print $4}' | grep -q ":${PORT}\$"; do
    PORT=$((PORT + 1)); tries=$((tries + 1))
    if (( tries > 200 )); then echo "no free port found" >&2; return 1; fi
  done
  export PORT ES_BASE_URL="http://127.0.0.1:${PORT}/v1"
}

es_log_dir() {
  ES_JOB_LOG="$ES_LOGS/${SLURM_JOB_ID:-local}"
  mkdir -p "$ES_JOB_LOG"
  export ES_JOB_LOG
}

start_vllm() {
  require_slurm_gpu || return 1
  require_idle_gpu || return 1
  pick_free_port || return 1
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
  echo "VLLM_USE_DEEP_GEMM=${VLLM_USE_DEEP_GEMM:-} VLLM_USE_FLASHINFER_SAMPLER=${VLLM_USE_FLASHINFER_SAMPLER:-} vllm ${args[*]} ${extra[*]}" > "$ES_JOB_LOG/vllm_cmd.txt"
  "$VLLM_VENV/bin/vllm" "${args[@]}" "${extra[@]}" > "$ES_JOB_LOG/vllm.log" 2>&1 &
  VLLM_PID=$!
  export VLLM_PID
  echo "vLLM pid $VLLM_PID on 127.0.0.1:$PORT, GPU $CUDA_VISIBLE_DEVICES ($MODEL @ $REVISION, variant $VARIANT)"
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

start_gpu_monitor() {  # nvidia-smi every 30 s, assigned GPU only (05 §4.4: peak GPU memory)
  nvidia-smi ${CUDA_VISIBLE_DEVICES:+-i "$CUDA_VISIBLE_DEVICES"} --query-gpu=timestamp,index,name,memory.used,memory.total,utilization.gpu \
    --format=csv,nounits -l 30 > "$ES_JOB_LOG/nvidia_smi.csv" 2>/dev/null &
  GPU_MON_PID=$!
  export GPU_MON_PID
}

count_failed_calls() {  # server-side count of non-2xx chat calls (the harness logs its own)
  local log="$ES_JOB_LOG/vllm.log" ok bad
  [[ -f "$log" ]] || return 0
  ok=$(grep -c 'POST /v1/chat/completions HTTP/1.1" 2' "$log" || true)
  bad=$(grep -c 'POST /v1/chat/completions HTTP/1.1" [345]' "$log" || true)
  echo "chat_calls_ok=$ok chat_calls_failed=$bad" | tee "$ES_JOB_LOG/call_counts.txt"
}

stop_all() {
  count_failed_calls || true
  [[ -n "${GPU_MON_PID:-}" ]] && kill "$GPU_MON_PID" 2>/dev/null
  if [[ -n "${VLLM_PID:-}" ]]; then
    kill "$VLLM_PID" 2>/dev/null
    wait "$VLLM_PID" 2>/dev/null
  fi
  # job-level accounting (no-op off SLURM); rerun later from a login node for final values
  (cd "$ES_REPO" && "$UV" run --frozen python scripts/sacct_export.py \
      "$ES_JOB_LOG/sacct.psv") || true
}
