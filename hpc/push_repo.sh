#!/bin/bash
# Run on the agent's machine: copy the committed repo (with .git, without local environments
# and run outputs) to the H100 server, and fetch results back. No credentials go to the server.
#   bash hpc/push_repo.sh push      # local -> server
#   bash hpc/push_repo.sh pull      # server runs/ and hpc_logs/ -> local
set -euo pipefail
cd "$(dirname "$0")/.."
: "${ES_SSH:=h100}"
: "${ES_REMOTE_REPO:=/data/student_storage/user1/effectshield/repo}"
case "${1:-}" in
  push)
    [[ -z "$(git status --porcelain)" ]] || { echo "commit first: the preflight refuses a dirty tree" >&2; exit 2; }
    ssh -o BatchMode=yes "$ES_SSH" "mkdir -p '$ES_REMOTE_REPO'"
    rsync -az --delete --exclude .venv --exclude hpc_logs --exclude runs --exclude '.*_cache' \
      --exclude __pycache__ -e 'ssh -o BatchMode=yes' ./ "$ES_SSH:$ES_REMOTE_REPO/" ;;
  pull)
    rsync -az -e 'ssh -o BatchMode=yes' "$ES_SSH:$ES_REMOTE_REPO/runs/" ./runs/
    rsync -az -e 'ssh -o BatchMode=yes' "$ES_SSH:$ES_REMOTE_REPO/hpc_logs/" ./hpc_logs/ ;;
  *) echo "usage: $0 push|pull" >&2; exit 2 ;;
esac
