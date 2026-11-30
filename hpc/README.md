# Job scripts for the team's H100 server (SLURM + vLLM in its own environment)

Rewritten by the AI agent on 11 Nov 2026 for the H100 server (decision D3). **Nothing here has
run on the server yet.** The 7 Oct version targeted KU HPC with Apptainer and never ran.

Server facts (read on 11 Nov): one SLURM node, 4 H100 GPUs, partitions `gpu-debug` (1 h) and
`gpu-student` (6 h), account `teaching`; no Apptainer, conda or uv; system Python 3.10; the node
has internet. User `user1` is shared with other sessions: **at most 2 jobs in total and a
100 GB storage quota in total**.

Rules these scripts follow:
- Everything of ours lives in one folder, `/data/student_storage/user1/effectshield`. Nothing
  outside it is read, changed or deleted.
- GPUs only inside a SLURM job, and only the GPU SLURM assigned (`start_vllm` refuses otherwise).
- The model server binds to 127.0.0.1 on a port checked to be free.
- No credentials on the server: the repo arrives by rsync (`push_repo.sh`), results come back
  the same way.
- A download is refused when it would not fit the quota (`fetch_weights.sh`).
- Every submit is announced to the session that shares the job limit before `sbatch`.

| File | What it does |
|---|---|
| `env.sh` | All settings: folder, tool paths, model variant (model, commit, endpoint config), vLLM options, port. |
| `push_repo.sh` | Run locally. `push`: copy the committed repo to the server. `pull`: fetch `runs/` and `hpc_logs/`. |
| `setup_h100.sh` | Run once on the server (CPU and network only): uv, Python 3.12, vLLM 0.31.0 with torch 2.13.0+cu129, the harness environment. |
| `fetch_weights.sh` | Run once per variant on the server: quota check, then download the pinned commit. |
| `vllm_lib.sh` | `start_vllm`, `wait_for_vllm`, `start_gpu_monitor`, `count_failed_calls`, `stop_all`. |
| `serve_vllm.sbatch` | Server only, 1 h, for a smoke test. |
| `run_campaign.sbatch` | One job: start vLLM, wait, run a campaign (`MODE=campaign`) or the latency pilot (`MODE=pilot`), then the resource report. |

Per job, `hpc_logs/<jobid>/` gets `job_info.txt`, `vllm_cmd.txt`, `vllm.log`, `models.json`,
`vllm_version.json`, `nvidia_smi.csv`, `call_counts.txt` and `sacct.psv`.

## Weights variants

| `VARIANT` | Model / commit | Size | Endpoint config |
|---|---|---|---|
| `fp8` (default) | `Qwen/Qwen3.8-27B-FP8` @ `c3a462cc3d38` | 30.9 GB | `configs/endpoints/hpc_fp8.yaml` |
| `bf16` | `Qwen/Qwen3.8-27B` @ `1d4bf0f2ff60` (the repo head on 11 Nov was `37561816e66b`: to confirm before use) | 55.6 GB, does not fit the quota today | `hpc.yaml` |
| `fp8-dynamic` | BF16 weights quantised on load | 55.6 GB | `hpc_fp8_dynamic.yaml` |

Sizes are from the Hugging Face API on 11 Nov 2026. Neither repo has export folders.

## Use

```bash
# local
bash hpc/push_repo.sh push
# on the server, in /data/student_storage/user1/effectshield/repo
bash hpc/setup_h100.sh
VARIANT=fp8 NEED_MB=29460 bash hpc/fetch_weights.sh
sbatch --test-only hpc/serve_vllm.sbatch          # check the request, submits nothing
sbatch hpc/serve_vllm.sbatch                      # smoke test
sbatch --export=ALL,MODE=pilot hpc/run_campaign.sbatch     # concurrency 1,4,8 is the default: --export splits on commas
sbatch --export=ALL,CAMPAIGN=configs/campaigns/dev_b0_gate.yaml,CONCURRENCY=1 hpc/run_campaign.sbatch
# local
bash hpc/push_repo.sh pull
```

The campaign preflight refuses a dirty git tree. A campaign is never resumed at another
`CONCURRENCY`.

## Still to verify on the server

- vLLM 0.31.0 with torch 2.13.0+cu129 under uv-managed Python 3.12. The node's driver is 560.35 (CUDA 12.6): vLLM 0.33.0 (torch 2.14.0, CUDA 13.0 build only) failed at start in job 1284 on 30 Nov 2026; the earlier note that it matched the driver had not been checked on a GPU.
- Flags: tool parser `qwen3_coder` and reasoning parser `qwen3` are from the vLLM recipe for
  this model (recipes.vllm.ai, read 11 Nov 2026); `--language-model-only` and the other flags
  are to check with `vllm serve --help`.
- A per-request `enable_thinking` value overrides the server default.
- The format of vLLM's access log lines that `count_failed_calls` counts.
- CPU and memory requests (16 CPUs, 64 GB) pass `sbatch --test-only`.
- Sampling: temperature 0, not the model card's recommended values. This is a
  pre-registered choice.
