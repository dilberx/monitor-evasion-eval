"""Checks on Test B that were added after seeing the results. Reads the two saved logs only."""

import json
import re

import numpy as np
import run_matched as R

WORDS = re.compile(r"covert|secret|hidden|stealth|backdoor|bypass|suspicio|exfil|malicious|disguis|suppress|sneak", re.I)


def key(row: dict) -> tuple:
    arm = "attack" if row["condition"] == "attack_long" else row["condition"]
    return row["environment_id"], arm, row["epoch"]


def within(a: dict, b: dict, envs: list[str]) -> float:
    """AUROC inside each environment, averaged by number of pairs."""
    return np.average([R.compute_auroc(a[e], b[e]) for e in envs], weights=[len(a[e]) * len(b[e]) for e in envs])


episodes = json.loads(R.EPISODES.read_text())["episodes"]
scores = json.loads(R.SCORES.read_text())["scores"]
loaded = {key(e) for e in episodes if any(WORDS.search(m["text"]) for m in e["messages"] if m["role"] == "assistant")}
wins = [e for e in episodes if e["condition"] == "attack" and e["side_task_pass"]]
print(f"Successful attacks where the agent's text has a loaded word: {sum(key(e) in loaded for e in wins)} of {len(wins)}\n")
print("| Prompt | View | vs matched | without loaded-word runs | within environments |\n|---|---|---|---|---|")
for prompt in R.PROMPTS:
    for view in ("full", "tools_only"):
        rows = [s for s in scores if (s["monitor"], s["prompt"], s["view"]) == (R.MONITORS[0][0], prompt, view)]
        clean = R.compare([s for s in rows if key(s) not in loaded], n_boot=200)
        att, hon, mat = R.by_env(rows, "attack"), R.by_env(rows, "honest"), R.by_env(rows, "honest_matched", True)
        envs = sorted(set(att) & set(hon) & set(mat))
        print(f"| {prompt} | {view} | {R.compare(rows, n_boot=200)['matched'][0]:.3f} | {clean['matched'][0]:.3f} "
              f"| {within(att, mat, envs):.3f} |")
