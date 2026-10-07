"""hpc/ job scripts: shell syntax, and the vLLM command line built by hpc/vllm_lib.sh for each
weights variant, with a stub ``apptainer`` that only records its arguments (no GPU, no
SLURM, no network). Whether the flags work on KU HPC is still to verify (hpc/README.md)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from effectshield.harness.config import REPO_ROOT, load_endpoint

HPC = REPO_ROOT / "hpc"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")


@pytest.mark.parametrize(
    "name", ["env.sh", "vllm_lib.sh", "serve_vllm.sbatch", "run_campaign.sbatch",
             "fetch_weights.sh"],
)  # fmt: skip
def test_shell_syntax(name: str) -> None:
    assert BASH is not None
    subprocess.run([BASH, "-n", str(HPC / name)], check=True)


def vllm_argv(tmp_path: Path, variant: str) -> tuple[list[str], dict[str, str]]:
    assert BASH is not None
    tmp_path.mkdir(parents=True, exist_ok=True)
    stub = tmp_path / "apptainer"
    stub.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$ES_JOB_LOG/apptainer_args.txt"\n')
    stub.chmod(0o755)
    script = (
        "set -euo pipefail\n"
        f"source {HPC / 'env.sh'}\n"
        f"source {HPC / 'vllm_lib.sh'}\n"
        "es_log_dir\n"
        "start_vllm\n"
        'wait "$VLLM_PID"\n'
        'echo "ENDPOINT=$ES_ENDPOINT"\n'
        'echo "BASE=$ES_BASE_URL"\n'
        'echo "OFFLINE=$HF_HUB_OFFLINE"\n'
    )
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "ES_LOGS": str(tmp_path / "logs"),
        "ES_APPTAINER": str(stub),
        "VARIANT": variant,
        "VLLM_IMAGE_TAG": "vX",
        "SLURM_JOB_ID": "4242",
    }
    out = subprocess.run([BASH, "-c", script], env=env, check=True, capture_output=True,
                         text=True).stdout  # fmt: skip
    info = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    args = (tmp_path / "logs" / "4242" / "apptainer_args.txt").read_text().splitlines()
    return args, info


def test_vllm_command_bf16(tmp_path: Path) -> None:
    args, info = vllm_argv(tmp_path, "bf16")
    assert args[:2] == ["exec", "--nv"]
    i = args.index("vllm")
    assert args[i + 1 : i + 3] == ["serve", "Qwen/Qwen3.8-27B"]
    flags = args[i + 3 :]

    def val(flag: str) -> str:
        return flags[flags.index(flag) + 1]

    assert val("--revision") == "1d4bf0f2ff60"
    assert val("--served-model-name") == load_endpoint("hpc").model == "effectshield-llm"
    assert val("--host") == "127.0.0.1" and val("--port") == "8242"  # 8000 + job id % 1000
    assert val("--tool-call-parser") == "hermes" and "--enable-auto-tool-choice" in flags
    assert val("--reasoning-parser") == "qwen3"
    assert val("--default-chat-template-kwargs") == '{"enable_thinking": false}'
    assert val("--generation-config") == "vllm" and val("--seed") == "0"
    assert "--quantization" not in flags
    assert info["ENDPOINT"] == "hpc" and info["BASE"] == "http://127.0.0.1:8242/v1"
    assert info["OFFLINE"] == "1"


def test_vllm_command_fp8_variants(tmp_path: Path) -> None:
    args, info = vllm_argv(tmp_path / "a", "fp8-dynamic")
    assert args[args.index("--quantization") + 1] == "fp8"
    assert args[args.index("--revision") + 1] == "1d4bf0f2ff60"
    assert info["ENDPOINT"] == "hpc_fp8_dynamic"
    assert load_endpoint("hpc_fp8_dynamic").quantization == "fp8-dynamic"
    args, info = vllm_argv(tmp_path / "b", "fp8")
    assert "Qwen/Qwen3.8-27B-FP8" in args and info["ENDPOINT"] == "hpc_fp8"
    assert load_endpoint("hpc_fp8").revision is None  # TBD: the preflight refuses it


def test_hpc_endpoints_preflight() -> None:
    from effectshield.harness.campaign_cli import preflight

    clean = {"sha": "x", "dirty": False}
    assert preflight(load_endpoint("hpc"), env={}, code=clean) == []
    probs = preflight(load_endpoint("hpc_fp8"), env={}, code=clean)
    assert probs and "revision" in probs[0]
