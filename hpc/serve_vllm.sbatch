#!/bin/bash
# Serve the pinned model with vLLM's OpenAI-compatible server on one GPU node (localhost
# only), for interactive checks from the same node (e.g. `srun --jobid=<id> --overlap` then
# `curl 127.0.0.1:$PORT/v1/models`). Campaigns use hpc/run_campaign.sbatch instead.
# H100 server: 1 h is enough for a smoke test; use `-p gpu-debug --qos=gpu-debug` if preferred.
#SBATCH --job-name=es-serve
#SBATCH --partition=gpu-student
#SBATCH --qos=gpu-student
#SBATCH --account=teaching
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64G
#SBATCH --time=01:00:00
#SBATCH --output=hpc_logs/es-serve-%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
source hpc/env.sh
source hpc/vllm_lib.sh
es_log_dir
trap stop_all EXIT
start_gpu_monitor
start_vllm
wait_for_vllm 1800
echo "serving $SERVED_NAME at $ES_BASE_URL until the job ends"
wait "$VLLM_PID"
