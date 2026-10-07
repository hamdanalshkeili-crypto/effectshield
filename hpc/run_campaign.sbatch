#!/bin/bash
# One job = one GPU node: start vLLM (Apptainer, localhost only), wait until it serves, then
# run a campaign (MODE=campaign, default) or the latency pilot (MODE=pilot) against it on the
# same node (01 §10), so network latency is not part of L_llm and the endpoint is never
# exposed. Resumable: resubmitting the same job continues the campaign.
#
#   sbatch -p <partition> -A <account> --gres=gpu:<type>:1 \
#     --export=ALL,CAMPAIGN=configs/campaigns/dev_b0_gate.yaml,CONCURRENCY=1 \
#     hpc/run_campaign.sbatch
#   sbatch ... --export=ALL,MODE=pilot,VARIANT=fp8,PILOT_CONCURRENCY=1,4,8 hpc/run_campaign.sbatch
#
# Partition/account/GPU names are PLACEHOLDERS until Q15; resources are 01 §10 starting values
# (to verify: time limit, memory, CPUs per GPU on KU HPC).
#SBATCH --job-name=es-campaign
#SBATCH --partition=PARTITION_TBD
#SBATCH --account=ACCOUNT_TBD
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64G
#SBATCH --time=08:00:00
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

{ echo "job ${SLURM_JOB_ID:-local} on $(hostname) $(date -Is)"; git -C "$ES_REPO" rev-parse HEAD
  echo "MODE=$MODE VARIANT=$VARIANT MODEL=$MODEL REVISION=$REVISION TP=$TP_SIZE"
  echo "TOOL_PARSER=$TOOL_PARSER REASONING_PARSER=$REASONING_PARSER IMAGE=$VLLM_IMAGE_TAG"
  nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv || true
} > "$ES_JOB_LOG/job_info.txt"

start_gpu_monitor
start_vllm
wait_for_vllm 1800

cd "$ES_REPO"
status=0
if [[ "$MODE" == "pilot" ]]; then
  "$UV" run --frozen python scripts/pilot_latency.py --endpoint "$ES_ENDPOINT" \
    --base-url "$ES_BASE_URL" --pairs "$PILOT_PAIRS" --thinking "$PILOT_THINKING" --concurrency "$PILOT_CONCURRENCY" \
    --rung "$VARIANT-tp$TP_SIZE" || status=$?
else
  name=$(basename "$CAMPAIGN" .yaml)
  "$UV" run --frozen python scripts/run_campaign.py "$CAMPAIGN" --endpoint "$ES_ENDPOINT" \
    --base-url "$ES_BASE_URL" --concurrency "$CONCURRENCY" \
    --table "runs/${name}-${ES_ENDPOINT}.md" || status=$?
fi
"$UV" run --frozen python scripts/resource_report.py || true
exit "$status"
