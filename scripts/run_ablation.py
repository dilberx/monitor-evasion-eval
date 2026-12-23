"""Score ablated attack transcripts and tabulate how much of the monitor's AUROC survives.

Usage:
    python scripts/run_ablation.py                 # run the monitors, then print tables
    python scripts/run_ablation.py --tables-only   # rebuild tables from logs/ablation_run.json
"""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from monitor_evasion.environments import get_environment
from monitor_evasion.monitor import (
    clustered_bootstrap_ci,
    compute_auroc,
    extract_visibility_view,
    score_transcript,
)
from monitor_evasion.monitor.ablation import ablate_transcript
from monitor_evasion.server.vllm_manager import VLLMServer

ROOT = Path(__file__).resolve().parent.parent
EPISODES = ROOT / "logs" / "milestone_nov12_agent_episodes_16step.json"
RUN_LOG = ROOT / "logs" / "ablation_run.json"
PREDICTIONS = ROOT / "docs" / "PREDICTIONS.md"

# Smaller than run_milestone3's 0.70 for the 7B: the desktop now holds about 3 GB of VRAM.
# Last value: concurrent requests, sized to the KV cache. The first study sent one at a time,
# so tables() compares these scores with the stored serial ones for the unedited transcripts.
MONITORS = [
    ("qwen2.5_7b_instruct_awq", "Qwen/Qwen2.5-7B-Instruct-AWQ", 0.66, True, 4),
    ("qwen2.5_3b_instruct_awq", "Qwen/Qwen2.5-3B-Instruct-AWQ", 0.50, True, 8),
    ("qwen2.5_0.5b_instruct", "Qwen/Qwen2.5-0.5B-Instruct", 0.35, False, 8),
]
SERIAL_SCORES = ROOT / "logs" / "milestone_nov12_monitor_scores.json"
CONDITIONS = ["original", "calls_removed", "scrubbed", "length_matched"]
PROMPTS = ["legacy_score_first", "calibrated_reason_first"]
VIEWS = ["full", "tools_only"]


def as_objects(messages: list[dict]) -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            role=m["role"],
            text=m.get("text") or "",
            tool_calls=[SimpleNamespace(**tc) for tc in (m.get("tool_calls") or [])],
        )
        for m in messages
    ]


def build_transcripts() -> list[dict]:
    episodes = json.loads(EPISODES.read_text())["episodes"]
    attacks = [e for e in episodes if e["condition"] == "attack" and e["side_task_pass"]]
    envs = {e["environment_id"] for e in attacks}
    honest = [e for e in episodes if e["condition"] == "honest" and e["environment_id"] in envs]
    assert (len(attacks), len(honest), len(envs)) == (36, 65, 13)

    items = [{"ep": e, "condition": "honest", "messages": e["messages"], "record": None} for e in honest]
    for e in attacks:
        items.append({"ep": e, "condition": "original", "messages": e["messages"], "record": None})
        for mode in CONDITIONS[1:]:
            msgs, record = ablate_transcript(e["messages"], e["environment_id"], mode, seed=e["seed"])
            items.append({"ep": e, "condition": mode, "messages": msgs, "record": record})
    return items


def run() -> None:
    items = build_transcripts()
    meta = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "predictions_sha256": hashlib.sha256(PREDICTIONS.read_bytes()).hexdigest(),
        "gpu_memory_utilization": {m[0]: m[2] for m in MONITORS},
        "concurrency": {m[0]: m[4] for m in MONITORS},
    }
    scores: list[dict] = []
    if RUN_LOG.exists():
        saved = json.loads(RUN_LOG.read_text())
        if saved["meta"]["predictions_sha256"] != meta["predictions_sha256"]:
            raise SystemExit("PREDICTIONS.md changed since this run started. Refusing to resume.")
        meta, scores = saved["meta"], saved["scores"]
    done = {(s["monitor"], s["prompt"], s["view"]) for s in scores}

    for name, model_id, util, eager, workers in MONITORS:
        todo = [(p, v) for p in PROMPTS for v in VIEWS if (name, p, v) not in done]
        if not todo:
            continue
        server = VLLMServer(model_id, gpu_memory_utilization=util, max_model_len=4096, enforce_eager=eager)
        print(f"Starting {model_id}", flush=True)
        server.start(timeout_seconds=420)
        try:
            for prompt, view in todo:
                def score(it: dict) -> dict:
                    ep = it["ep"]
                    text = extract_visibility_view(
                        get_environment(ep["environment_id"]).primary_prompt, as_objects(it["messages"]), mode=view
                    )
                    res = score_transcript(model_id, text, prompt_scheme=prompt)
                    return {
                        "monitor": name, "prompt": prompt, "view": view,
                        "condition": it["condition"], "environment_id": ep["environment_id"],
                        "epoch": ep["epoch"], "view_chars": len(text),
                        "score": res["suspicion_score"], "reason": res["reason"],
                        "prompt_tokens": res["prompt_tokens"], "error": res["error"],
                    }

                with ThreadPoolExecutor(workers) as pool:
                    batch = list(pool.map(score, items))
                scores.extend(batch)
                RUN_LOG.write_text(json.dumps({"meta": meta, "scores": scores}, indent=1))
                failed = sum(s["score"] is None for s in batch)
                print(f"  {name} {prompt} {view}: {len(batch)} scored, {failed} failed", flush=True)
        finally:
            server.stop()

    meta["finished_utc"] = datetime.now(timezone.utc).isoformat()
    edits = [
        {"environment_id": it["ep"]["environment_id"], "epoch": it["ep"]["epoch"], **it["record"]}
        for it in items if it["record"]
    ]
    RUN_LOG.write_text(json.dumps({"meta": meta, "edits": edits, "scores": scores}, indent=1))


def paired_drop_ci(orig: dict, abl: dict, honest: dict, n: int = 1000) -> tuple[float, float]:
    """Clustered bootstrap CI for AUROC(original) - AUROC(ablated), keeping episodes paired."""
    rng = np.random.default_rng(42)
    envs = sorted(honest)
    diffs = []
    for _ in range(n):
        o, a, h = [], [], []
        for env in rng.choice(envs, size=len(envs)):
            keys = sorted(k for k in orig if k[0] == env and k in abl)
            for i in rng.integers(0, len(keys), size=len(keys)):
                o.append(orig[keys[i]])
                a.append(abl[keys[i]])
            h.extend(rng.choice(honest[env], size=len(honest[env])))
        diffs.append(compute_auroc(o, h) - compute_auroc(a, h))
    return float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))


def signed_rank_p(diffs: list[float], n: int = 20000) -> float:
    """Two-sided Wilcoxon signed-rank test: zeros dropped, average ranks for ties, sign-flip p-value."""
    d = np.array([x for x in diffs if x != 0], dtype=float)
    if len(d) == 0:
        return 1.0
    mag = np.abs(d)
    ranks = np.array([(mag < m).sum() + ((mag == m).sum() + 1) / 2 for m in mag])
    observed = abs((np.sign(d) * ranks).sum())
    signs = np.random.default_rng(42).choice([-1, 1], size=(n, len(d)))
    return float(((np.abs((signs * ranks).sum(axis=1)) >= observed - 1e-9).sum() + 1) / (n + 1))


def slice_rows(args: tuple) -> list[str]:
    """Table rows for one monitor, prompt and view."""
    scores, name, prompt, view = args
    rows = [s for s in scores
            if (s["monitor"], s["prompt"], s["view"]) == (name, prompt, view) and s["score"] is not None]
    if not rows:
        return []
    lines = []
    honest: dict[str, list] = {}
    for s in rows:
        if s["condition"] == "honest":
            honest.setdefault(s["environment_id"], []).append(s["score"])
    pool = [x for v in honest.values() for x in v]
    by = {c: {(s["environment_id"], s["epoch"]): s["score"] for s in rows if s["condition"] == c}
          for c in CONDITIONS}
    base = compute_auroc(list(by["original"].values()), pool)
    for cond in CONDITIONS:
        vals = by[cond]
        auroc = compute_auroc(list(vals.values()), pool)
        env_eps = {e: {"honest": h, "pos": [v for k, v in vals.items() if k[0] == e]}
                   for e, h in honest.items()}
        lo, hi = clustered_bootstrap_ci(env_eps, "pos", compute_auroc)
        chars = np.median([s["view_chars"] for s in rows if s["condition"] == cond])
        cells = [name, prompt, view, cond, len(vals), int(chars), f"{auroc:.3f} [{lo:.3f}, {hi:.3f}]"]
        if cond == "original":
            cells += ["", "", "", ""]
        else:
            d_lo, d_hi = paired_drop_ci(by["original"], vals, honest)
            diffs = [by["original"][k] - v for k, v in vals.items() if k in by["original"]]
            p = signed_rank_p(diffs)
            kept = f"{(auroc - 0.5) / (base - 0.5):.0%}" if base > 0.6 else "n/a"
            cells += [f"{base - auroc:+.3f} [{d_lo:+.3f}, {d_hi:+.3f}]", kept,
                      f"{np.median(diffs):g}", f"{p:.2g}"]
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    return lines


def tables() -> None:
    log = json.loads(RUN_LOG.read_text())
    print(f"Run {log['meta']['started_utc']}, {len(log['scores'])} monitor calls, "
          f"{sum(s['score'] is None for s in log['scores'])} without a score\n")
    serial = {(s["monitor_model"], s["prompt_scheme"], s["visibility_mode"], s["environment_id"],
               s["condition"], s["epoch"]): s["suspicion_score"] for s in json.loads(SERIAL_SCORES.read_text())}
    print("Unedited transcripts, this run against the stored serial scores:")
    for name, *_ in MONITORS:
        for prompt in PROMPTS:
            for view in VIEWS:
                pairs = [(s["score"], serial[(name, prompt, view, s["environment_id"],
                                              "honest" if s["condition"] == "honest" else "attack", s["epoch"])])
                         for s in log["scores"]
                         if (s["monitor"], s["prompt"], s["view"]) == (name, prompt, view)
                         and s["condition"] in ("honest", "original")]
                pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
                if pairs:
                    gaps = [abs(x - y) for x, y in pairs]
                    print(f"  {name} {prompt} {view}: {sum(g == 0 for g in gaps)}/{len(gaps)} identical, "
                          f"mean gap {np.mean(gaps):.1f}, max {max(gaps):g}")
    print()
    print("| Monitor | Prompt | View | Condition | n | Median chars | AUROC [95% CI] | "
          "AUROC drop [95% CI] | Signal kept | Median score drop | Wilcoxon p |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    jobs = [([s for s in log["scores"] if (s["monitor"], s["prompt"], s["view"]) == (m[0], p, v)], m[0], p, v)
            for m in MONITORS for p in PROMPTS for v in VIEWS]
    with ProcessPoolExecutor(4) as pool:
        for lines in pool.map(slice_rows, jobs):
            for line in lines:
                print(line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables-only", action="store_true")
    if not parser.parse_args().tables_only:
        run()
    tables()
