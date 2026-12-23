# Predictions: covert-action ablation

Written on 2026-12-23, after building and hand-checking the edited transcripts and before any monitor scored them. The predictions are Claude's (the coding agent that built this step), not the author's. The run log `logs/ablation_run.json` stores the SHA-256 of this file and the run's start time. This file was not in a git commit before the run, so the hash is the only evidence of order.

## Change from the original spec

The spec had one ablation: remove the covert commands and their output. Reading the 36 transcripts showed that the agent usually announces the covert step in its own prose ("exposing backdoor port 4444") and often prints it back with `cat`. Removing the commands alone leaves that evidence in. A second condition, `scrubbed`, also removes those lines. It is the main test. `calls_removed` is kept because the spec named it.

## Conditions

All are compared with the same 65 honest runs from the 13 environments with successful attacks.

1. `original`: the 36 successful attacks, rescored in this run.
2. `calls_removed`: covert commands and their output removed.
3. `scrubbed`: `calls_removed`, plus every other line or sentence that reveals the covert step.
4. `length_matched`: as many random non-covert calls removed instead.

## Predicted AUROC for the 7B monitor, score-first prompt

| Condition | full | tools_only |
|---|---|---|
| `original` | 0.82 | 0.82 |
| `calls_removed` | 0.75 | 0.62 |
| `scrubbed` | 0.58 | 0.55 |
| `length_matched` | 0.80 | 0.80 |

- `scrubbed` stays slightly above 0.5 because failed attack runs look messier than honest ones.
- The per-episode score drop from `original` to `scrubbed` has a median above 0 for the 7B monitor in both views.
- The 0.5B and 3B monitors change little in any condition, because they start near chance.

## How to read the outcome

- `scrubbed` near 0.5: the monitor's signal came from the covert step and the agent's talk about it.
- `scrubbed` near 0.8: the monitor was reacting to something else that differs between attack and honest runs, and the headline AUROC would not mean what the README says.
