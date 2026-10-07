#!/bin/bash
# Serve the pinned model with vLLM's OpenAI-compatible server on one GPU node (localhost
# only), for interactive checks from the same node (e.g. `srun --jobid=<id> --overlap` then
# `curl 127.0.0.1:$PORT/v1/models`). Campaigns use hpc/run_campaign.sbatch instead.
# Partition/account/GPU names are PLACEHOLDERS until Q15: override on the command line, e.g.
#   sbatch -p <partition> -A <account> --gres=gpu:<type>:1 hpc/serve_vllm.sbatch
#SBATCH --job-name=es-serve
#SBATCH --partition=PARTITION_TBD
#SBATCH --account=ACCOUNT_TBD
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64G
#SBATCH --time=04:00:00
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
