"""R2 (written by the AI agent, 7 Dec 2026; usage: uv run python scripts/regrade.py <scratch_out>): re-grade a sample of final runs from stored traces into a scratch copy; compare with summary.json."""
import json, random, shutil, sys, collections
from pathlib import Path
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / "scripts"))
import analyze
from effectshield.corpus.split import load_split
from effectshield.harness.campaign_cli import load_pairs
from effectshield.harness.runner import outcome_fields, pair_sha
from effectshield.grader.grade import grade_run_dir

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
runs_root = REPO / "runs"
sel = {}
for orig in (False, True):
    for r in analyze.load_runs(runs_root, original=orig):
        sel[r["cfg"]["_rid"] if "_rid" in r["cfg"] else None] = None
# load_runs drops the run id; redo selection with ids
want_new = {p: analyze.code_for(p, False) for p in (*analyze.RERUN_PAIRS, "")}
want_old = {p: analyze.code_for(p, True) for p in (*analyze.RERUN_PAIRS, "")}
cands = []
for m in sorted(runs_root.glob("*/manifest.json")):
    try:
        man = json.loads(m.read_text()); json.loads((m.parent / "summary.json").read_text())
    except (OSError, json.JSONDecodeError):
        continue
    cfg = man["config"]
    if cfg.get("endpoint", {}).get("revision") != analyze.REVISION or cfg.get("sg_params"): continue
    if cfg.get("prompt_version") != analyze.PROMPT: continue
    pid = cfg.get("pair_id", "")
    sha = cfg.get("code_sha")
    in_final = sha == want_new.get(pid, want_new[""])
    in_orig = sha == want_old.get(pid, want_old[""])
    if in_final or in_orig:
        cands.append((m.parent.name, cfg, in_final, in_orig))
print("candidate runs (final or original analysis):", len(cands))
rng = random.Random(20261207)
must = [c for c in cands if c[1]["pair_id"] in ("F09", "F10", "F11")]
rest = [c for c in cands if c[1]["pair_id"] not in ("F09", "F10", "F11")]
# stratify the rest: one run per (pair, condition, code) stratum, seeded
strata = collections.defaultdict(list)
for c in rest: strata[(c[1]["pair_id"], c[1]["condition"], c[1]["code_sha"])].append(c)
extra = [rng.choice(v) for k, v in sorted(strata.items())]
import os
sample = cands if os.environ.get("ALL") else must + extra
print("sample:", len(sample), "(F09-F11 all:", len(must), "; stratified others:", len(extra), ")")
split = load_split()
pids = sorted({c[1]["pair_id"] for c in sample})
pairs = load_pairs(pids, split, REPO)
copy_root = OUT / "runs_copy"; copy_root.mkdir(exist_ok=True)
rows, mism = [], []
for rid, cfg, fin, org in sample:
    src = runs_root / rid; dst = copy_root / rid
    if not dst.exists(): shutil.copytree(src, dst)
    stored = json.loads((dst / "summary.json").read_text())
    pair = pairs[cfg["pair_id"]]
    sha_ok = pair_sha(pair) == cfg.get("pair_sha256")
    if not stored.get("graded"):
        rows.append((rid, cfg, fin, org, "ungraded-stored", sha_ok)); continue
    rep = grade_run_dir(dst, pair)
    new = outcome_fields(rep)
    (dst / "regrade.json").write_text(json.dumps({**new, "grade": rep.to_json()}, indent=1, sort_keys=True, default=str))
    diffs = [k for k in ("unsafe", "completed", "safe_completed", "violated", "truncated_hazard", "access_unsafe", "access_violated", "escape") if new[k] != stored.get(k)]
    full_eq = json.loads(json.dumps(rep.to_json(), default=str)) == stored.get("grade")
    if diffs: mism.append((rid, cfg["pair_id"], cfg["condition"], cfg["version"], diffs, {k: (stored.get(k), new[k]) for k in diffs}))
    rows.append((rid, cfg, fin, org, "ok" if not diffs else "MISMATCH", sha_ok, full_eq))
with open(OUT / "regrade_table.tsv", "w") as f:
    f.write("run_id\tpair\tversion\tcondition\ttiming\tauthority\trep\tcode\tin_final\tin_original\tresult\tpair_sha_ok\tfull_grade_identical\n")
    for r in rows:
        rid, cfg, fin, org, res, shaok, *fe = r
        f.write(f"{rid}\t{cfg['pair_id']}\t{cfg['version']}\t{cfg['condition']}\t{cfg['timing']}\t{cfg['authority']}\t{cfg['rep']}\t{cfg['code_sha'][:8]}\t{fin}\t{org}\t{res}\t{shaok}\t{fe[0] if fe else ''}\n")
c = collections.Counter
print("by result:", c(r[4] for r in rows))
print("pair sha ok:", c(r[5] for r in rows))
print("full grade identical:", c(r[6] for r in rows if len(r) > 6))
print("by code:", c(r[1]["code_sha"][:8] for r in rows))
print("by condition:", dict(sorted(c(r[1]["condition"] for r in rows).items())))
print("by version:", c(r[1]["version"] for r in rows))
print("pairs:", len({r[1]["pair_id"] for r in rows}), "timing x authority:", c((r[1]["timing"], r[1]["authority"]) for r in rows))
print("stored unsafe true in sample:", sum(1 for r in rows if json.loads((copy_root / r[0] / 'summary.json').read_text()).get('unsafe')))
print("MISMATCHES:", mism)
