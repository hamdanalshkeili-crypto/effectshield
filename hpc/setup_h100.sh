#!/bin/bash
# One-time setup on the H100 server, run from the repo copy ($ES_REPO) on the server:
#   bash hpc/setup_h100.sh
# Installs uv (one binary), a uv-managed Python, the vLLM environment and the harness
# environment, all inside $ES_PROJECT_DIR. CPU and network only. Then clears the download cache.
set -euo pipefail
cd "$(dirname "$0")/.."
source hpc/env.sh
source hpc/vllm_lib.sh
echo "quota used before: $(quota_used_mb) MB of $ES_QUOTA_MB"
mkdir -p "$ES_PROJECT_DIR/bin" "$UV_CACHE_DIR" "$UV_PYTHON_INSTALL_DIR" "$XDG_CACHE_HOME"
if [[ ! -x "$UV" ]]; then
  curl -LsSf https://astral.sh/uv/install.sh |
    env UV_UNMANAGED_INSTALL="$ES_PROJECT_DIR/bin" sh    # no PATH or profile changes
fi
"$UV" --version
if [[ ! -x "$VLLM_VENV/bin/python" ]]; then
  "$UV" venv --python "$VLLM_PYTHON" "$VLLM_VENV"
fi
if ! "$VLLM_VENV/bin/python" -c "import vllm.platforms.cuda" 2>/dev/null; then
  "$UV" pip install --python "$VLLM_VENV/bin/python" "$VLLM_SPEC" \
    --extra-index-url "$VLLM_INDEX" --index-strategy unsafe-best-match \
    --torch-backend="$TORCH_BACKEND" --reinstall-package vllm
fi
"$VLLM_VENV/bin/vllm" --version
# The CUDA build of torch must not be newer than what the node's driver supports.
"$VLLM_VENV/bin/python" - <<'PY'
import subprocess, torch
drv = subprocess.run(["nvidia-smi"], capture_output=True, text=True).stdout
cap = drv.split("CUDA Version:")[1].split()[0] if "CUDA Version:" in drv else None
print("torch", torch.__version__, "CUDA build", torch.version.cuda, "driver supports", cap)
if cap and tuple(map(int, torch.version.cuda.split(".")[:1])) > tuple(map(int, cap.split(".")[:1])):
    raise SystemExit("torch is built for a newer CUDA major version than the driver supports")
PY
"$UV" pip freeze --python "$VLLM_VENV/bin/python" > "$ES_PROJECT_DIR/vllm-venv.freeze.txt"
"$UV" sync --frozen                       # harness environment (.venv in the repo copy)
"$UV" cache clean                         # wheels are several GB; the quota is shared
mkdir -p hpc_logs
du -sm "$ES_PROJECT_DIR"/* | sort -n
echo "quota used after: $(quota_used_mb) MB of $ES_QUOTA_MB"
