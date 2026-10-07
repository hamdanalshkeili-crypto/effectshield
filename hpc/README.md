# HPC job scripts (KU HPC, SLURM + Apptainer + vLLM)

Written by the AI agent on Wed 7 Oct 2026 **without access to KU HPC**. Nothing here has run
on a GPU node yet. Partition, account, GPU type, time limits, storage paths, the Apptainer
module and internet access on compute nodes are **placeholders until Q15 is answered**
(QUESTIONS.md). Plan: `plan/sections/01_architecture.md` §10, `05_harness_analysis.md` §4.

| File | What it does |
|---|---|
| `env.sh` | All settings (storage, container, model variant → model/revision/endpoint config, vLLM options, per-job port). Every `TBD` is a placeholder. |
| `vllm_lib.sh` | `start_vllm` (Apptainer `exec --nv … vllm serve`), `wait_for_vllm` (polls `/v1/models`, saves `/version`), `start_gpu_monitor` (`nvidia-smi` every 30 s), `stop_all` (stops both, writes the job's `sacct` export). |
| `serve_vllm.sbatch` | Server only, for interactive checks on the node (localhost). |
| `run_campaign.sbatch` | One GPU node: start vLLM, wait, then `MODE=campaign` (`scripts/run_campaign.py`, `--concurrency $CONCURRENCY`) or `MODE=pilot` (`scripts/pilot_latency.py`), then `scripts/resource_report.py`. Server and harness on the same node over 127.0.0.1. |
| `fetch_weights.sh` | Login node, once per variant: `apptainer pull` the vLLM image and download the pinned weights into `$HF_HOME` (compute nodes run with `HF_HUB_OFFLINE=1`). |

Per job, `hpc_logs/<jobid>/` gets `job_info.txt`, `vllm_cmd.txt`, `vllm.log`, `models.json`,
`vllm_version.json`, `nvidia_smi.csv` and `sacct.psv`; SLURM's own output goes to
`hpc_logs/es-*-<jobid>.out`. `hpc_logs/` is git-ignored; `scripts/resource_report.py` reads it.

## Weights variants (GPU-fit ladder, 01 §10)

| `VARIANT` | Model / revision | vLLM | Endpoint config |
|---|---|---|---|
| `bf16` (default) | `Qwen/Qwen3.8-27B` @ `1d4bf0f2ff60` | — (needs an 80 GB GPU) | `configs/endpoints/hpc.yaml` |
| `fp8` | `Qwen/Qwen3.8-27B-FP8` (repo exists per the model card; **revision TBD**: set `FP8_REVISION` and `revision:` in `hpc_fp8.yaml`) | — | `hpc_fp8.yaml` (preflight refuses it while `revision` is null) |
| `fp8-dynamic` | `Qwen/Qwen3.8-27B` @ `1d4bf0f2ff60` | `--quantization fp8` (on load; native FP8 needs Hopper/Ada, to verify) | `hpc_fp8_dynamic.yaml` |
| int4 / TP 2 | not prepared (AWQ/GPTQ repo to choose; `TP_SIZE=2` with `--gres=gpu:2`) | | |

Each endpoint config carries `quantization`, which enters the endpoint pin and so every
`run_id` and manifest; the served model's `/models` entry (`root`) is in each manifest.

## Typical use (once Q15 is answered)

```bash
# login node, once
git clone <private repo> $ES_PROJECT_DIR/effectshield && cd $ES_PROJECT_DIR/effectshield
uv sync --frozen                                  # uv on HPC: to verify (else pip + venv)
export VLLM_IMAGE_TAG=<pinned tag>                # recorded in job_info.txt
VARIANT=bf16 bash hpc/fetch_weights.sh
mkdir -p hpc_logs

# pilot, one job per ladder rung (writes a section of plan/PILOT.md; commit it afterwards)
sbatch -p <partition> -A <account> --gres=gpu:<type>:1 \
  --export=ALL,MODE=pilot,VARIANT=bf16,PILOT_CONCURRENCY=1,4,8 hpc/run_campaign.sbatch

# gate campaign on the pinned model (resubmit the same command to resume)
sbatch -p <partition> -A <account> --gres=gpu:<type>:1 \
  --export=ALL,CAMPAIGN=configs/campaigns/dev_b0_gate.yaml,CONCURRENCY=1 hpc/run_campaign.sbatch

# after the job: final accounting from the login node, then the resource table
uv run python scripts/sacct_export.py hpc_logs/<jobid>/sacct.psv --job <jobid>
make resources
```

The campaign preflight refuses a dirty git tree, so commit `plan/PILOT.md` (written by a
pilot job) before the next campaign job. A campaign is never resumed at another
`CONCURRENCY` (the CLI refuses; 05 §4.3).

## What was checked against the documentation (7 Oct 2026) and what is still to verify

Checked on docs.vllm.ai (latest docs, `vllm serve` CLI reference, tool-calling and reasoning
pages) and the Hugging Face model card of `Qwen/Qwen3.8-27B`:

| Item | Status |
|---|---|
| `vllm serve` flags used: `--revision`, `--served-model-name`, `--host`, `--port`, `--tensor-parallel-size`, `--max-model-len`, `--gpu-memory-utilization`, `--seed`, `--generation-config`, `--enable-auto-tool-choice`, `--tool-call-parser`, `--reasoning-parser`, `--default-chat-template-kwargs`, `--enable-prefix-caching`, `--enable-prompt-tokens-details`, `--quantization` | **Listed** in the vLLM CLI reference (latest). Not checked against the specific image tag we will pin: **to verify** with `vllm serve --help` inside the image. |
| `--generation-config vllm` | Documented: ignore the model's `generation_config.json` and use vLLM defaults, so only the sampling we send (temperature 0, top_p 1, max_tokens 1024) applies. The model card recommends other sampling (non-thinking: T 0.7, top_p 0.8, top_k 20, presence 1.5); our sampling is a pre-registered choice (00 C17), not the card's. |
| `--enable-auto-tool-choice` | Documented as mandatory for the model to emit its own tool calls with `tool_choice: auto` (what the client sends). |
| Tool-call parser for Qwen3.8 | **To verify.** vLLM documents `hermes` for Qwen2.5 / QwQ (Hermes-style `<tool_call>` template) and `qwen3_xml` for Qwen3-Coder; the Qwen3.8 model card shows only `vllm serve "Qwen/Qwen3.8-27B"` with no parser. Default here `TOOL_PARSER=hermes`; the pilot's parse rate decides (the client's strict `<tool_call>` fallback parser covers text-only replies, equally in every condition). |
| Reasoning parser | `qwen3` documented for Qwen3; for Qwen3.8 **to verify**. With thinking off it should not matter. The reasoning text is returned in `reasoning` (renamed from `reasoning_content`; the client reads both). |
| Thinking off | Documented per request as `chat_template_kwargs: {"enable_thinking": false}` (what `OpenAIChatClient` sends, also on the model card) and as a server default via `--default-chat-template-kwargs`. That a per-request value overrides the server default (needed for the pilot's thinking-on cell) is **to verify**. |
| Per-request queue/server time | `--enable-per-request-metrics` is listed in the CLI reference; the response fields are unknown here, so it is **not enabled** (add it through `EXTRA_VLLM_ARGS` after checking; 01 §6 logs `queue_ms`/`server_ms` "where vLLM exposes them"). |
| Container | Official image `vllm/vllm-openai:<tag>` (docs). Docker needs `--ipc=host` or `--shm-size`; Apptainer shares the host `/dev/shm` and passes the host environment by default — **to verify** on KU's Apptainer configuration. The tag to pin is **TBD**. `GET /version`: **to verify** (the job ignores a failure). |
| Weights download | `hf download <repo> --revision <rev>` inside the image: **to verify** (older hub: `huggingface-cli download`). |
| SLURM | Directives, `--gres=gpu:1`, 16 CPUs, 64 GB, 8 h are 01 §10 starting values: **to verify** (partition, account, GPU type string, time limit, whether `sacct` reports `gres/gpu` in `AllocTRES`). `--output` paths need `hpc_logs/` to exist. |
| `uv` on HPC, internet on login/compute nodes | **To verify** (Q15). |

Not built: SLURM array sharding of a campaign (01 §10 sketch) — one job runs a whole campaign
at a fixed concurrency; long campaigns are resumed by resubmitting the same job.
