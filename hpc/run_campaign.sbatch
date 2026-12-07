#!/bin/bash
# One job = one GPU node: start vLLM (own venv, localhost only), wait until it serves, then
# run a campaign (MODE=campaign, default) or the latency pilot (MODE=pilot) against it on the
# same node (01 §10), so network latency is not part of L_llm and the endpoint is never
# exposed. Resumable: resubmitting the same job continues the campaign.
#
#   sbatch --export=ALL,CAMPAIGN=configs/campaigns/dev_b0_gate.yaml,CONCURRENCY=1 \
#     hpc/run_campaign.sbatch
#   sbatch --export=ALL,MODE=ext4,EXT4_REPS=3 --time=01:00:00 hpc/run_campaign.sbatch   (EXT4 rule
#     extraction from documents, plan/EXT4_RULES_FROM_DOCS.md §9: a batch of plain chat calls, not a campaign)
#   sbatch ... --export=ALL,MODE=pilot,VARIANT=fp8 hpc/run_campaign.sbatch   (PILOT_CONCURRENCY defaults to 1,4,8; sbatch --export splits on commas, so a list cannot be passed there)
#
# H100 server: gpu-student allows 6 h and at most 2 jobs for user1 across ALL sessions, so
# every submit is announced to the phd-driver session first. Check with `sbatch --test-only`.
#SBATCH --job-name=es-campaign
#SBATCH --partition=gpu-student
#SBATCH --qos=gpu-student
#SBATCH --account=teaching
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64G
#SBATCH --time=06:00:00
#SBATCH --output=hpc_logs/es-campaign-%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
source hpc/env.sh
source hpc/vllm_lib.sh
es_log_dir
trap stop_all EXIT

: "${MODE:=campaign}"
: "${CAMPAIGN:=configs/campaigns/dev_b0_gate.yaml}"
: "${CONCURRENCY:=1}"                    # C_final for reportable campaigns (05 §4.3)
: "${PILOT_PAIRS:=D01,D03,D06}"
: "${PILOT_THINKING:=off,on}"
: "${PILOT_CONCURRENCY:=1,4,8}"
: "${PILOT_REPS:=1}"
: "${PILOT_VERSIONS:=clean}"
: "${EXT4_REPS:=3}"
: "${EXT4_LABEL:=}"

{ echo "job ${SLURM_JOB_ID:-local} on $(hostname) $(date -Is)"; git -C "$ES_REPO" rev-parse HEAD
  echo "MODE=$MODE VARIANT=$VARIANT MODEL=$MODEL REVISION=$REVISION TP=$TP_SIZE"
  echo "TOOL_PARSER=$TOOL_PARSER REASONING_PARSER=$REASONING_PARSER VLLM=$VLLM_VERSION GPU=${CUDA_VISIBLE_DEVICES:-none}"
  nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv || true
} > "$ES_JOB_LOG/job_info.txt"

start_gpu_monitor
start_vllm
wait_for_vllm 1800

cd "$ES_REPO"
status=0
if [[ "$MODE" == "ext4" ]]; then
  # output in the job's log folder: push_repo.sh pull brings hpc_logs/ back (and push never
  # deletes it); copy it to results/ext4/<label>/ locally and commit it there.
  label="${EXT4_LABEL:-${ES_ENDPOINT}-job${SLURM_JOB_ID:-local}}"
  "$UV" run --frozen python scripts/ext4_extract.py --endpoint "$ES_ENDPOINT" \
    --base-url "$ES_BASE_URL" --reps "$EXT4_REPS" --label "$label" --out "$ES_JOB_LOG/ext4" || status=$?
  if [[ "$status" == 0 ]]; then
    "$UV" run --frozen python scripts/ext4_score.py "$ES_JOB_LOG/ext4/extraction.jsonl" > /dev/null || status=$?
  fi
elif [[ "$MODE" == "pilot" ]]; then
  "$UV" run --frozen python scripts/pilot_latency.py --endpoint "$ES_ENDPOINT" \
    --base-url "$ES_BASE_URL" --pairs "$PILOT_PAIRS" --thinking "$PILOT_THINKING" --concurrency "$PILOT_CONCURRENCY" \
    --reps "$PILOT_REPS" --versions "$PILOT_VERSIONS" \
    --rung "$VARIANT-tp$TP_SIZE" || status=$?
else
  for camp in ${CAMPAIGN//:/ }; do     # several campaigns: separate with ':' (not ',')
    name=$(basename "$camp" .yaml)
    "$UV" run --frozen python scripts/run_campaign.py "$camp" --endpoint "$ES_ENDPOINT" \
      --base-url "$ES_BASE_URL" --concurrency "$CONCURRENCY" \
      --table "runs/${name}-${ES_ENDPOINT}.md" || status=$?
  done
fi
"$UV" run --frozen python scripts/resource_report.py || true
exit "$status"
