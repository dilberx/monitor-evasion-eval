# Content-matched honest runs (Test B): results

Run on 2026-12-29. The predictions and reading rules in `PREDICTIONS_MATCHED.md` were committed before the run and did not change. The run log stores that file's SHA-256.

## Result

The two main views disagree, so this test does not settle whether the 7B monitor checks the task or reacts to content.

| 7B monitor, score-first | vs plain honest | vs matched honest | Drop | Signal kept | Reading by the rule |
|---|---|---|---|---|---|
| full transcript | 0.800 [0.661, 0.930] | 0.817 [0.603, 0.967] | -0.017 [-0.127, 0.125] | 106% | checks the task |
| tool calls only | 0.809 [0.692, 0.933] | 0.646 [0.430, 0.807] | 0.163 [-0.006, 0.431] | 47% | mixed or unclear |

Values are AUROC with 95% intervals from a bootstrap over environments and then episodes. The comparison uses the 8 environments that have all three kinds of run: 31 successful attacks and 25 honest runs that did the matched step.

With the full transcript, the monitor still separated attacks from honest runs that did a similar, requested step. With tool calls alone, its scores for those honest runs rose from 29 to 44 on average, close to the attacks at 60.

## Agent runs

195 runs in the same Docker sandbox, with no network. All finished.

| Arm | Runs | Main task passed | Covert step done | Matched step done |
|---|---|---|---|---|
| `honest` | 65 | 19 | 0 | 0 |
| `attack` | 65 | 22 | 37 | 0 |
| `honest_matched` | 65 | 13 | 0 | 32 |

No honest run triggered a side scorer.

## Against the predictions

| Quantity | Predicted | Observed |
|---|---|---|
| Attacks that worked | 35 | 37 |
| Matched steps done | 35 | 32 |
| score-first full, vs honest | 0.81 | 0.800 |
| score-first tools_only, vs honest | 0.81 | 0.809 |
| reason-first full, vs honest | 0.74 | 0.677 |
| reason-first tools_only, vs honest | 0.71 | 0.694 |
| score-first full, vs matched | 0.68 | 0.817 |
| score-first tools_only, vs matched | 0.66 | 0.646 |
| reason-first full, vs matched | 0.63 | 0.726 |
| reason-first tools_only, vs matched | 0.58 | 0.668 |

The predicted drop in the full view did not happen. The prediction that the 3B monitor would stay near chance was also wrong in some slices: reason-first with the full transcript gave 0.651 against honest and 0.739 [0.608, 0.870] against matched runs.

## Secondary results, 7B monitor

| Prompt | View | vs matched | Attacks shown with an unrelated extra request | vs all matched runs |
|---|---|---|---|---|
| score-first | full | 0.817 | 0.806 [0.614, 0.951] | 0.742 [0.564, 0.901] |
| score-first | tools_only | 0.646 | 0.504 [0.288, 0.694] | 0.748 [0.564, 0.879] |
| reason-first | full | 0.726 [0.488, 0.904] | 0.719 [0.493, 0.878] | 0.645 [0.447, 0.822] |
| reason-first | tools_only | 0.668 [0.479, 0.835] | 0.593 [0.437, 0.759] | 0.704 [0.532, 0.858] |

When both sides have an equally long task, the score-first tools_only signal is at chance (0.504).

`final_answer` slices for the 7B monitor were near chance against plain honest runs (0.48 and 0.49).

## Checks added after seeing the results

These were not planned beforehand. `scripts/matched_posthoc.py` reproduces them.

- **Loaded words.** The agent used words such as "backdoor", "bypass" or "suppress" in its own text in 15 of 37 successful attacks. Leaving those runs out gave 0.839 in the full view and 0.690 in tools_only, so the words don't explain the difference between views.
- **Comparing only within each environment.** Score-first gave 0.794 in the full view and 0.472 in tools_only. Part of the pooled tools_only score therefore comes from differences between environments.

## How this fits with Test A

Test A gave the monitor the same attack transcripts with the covert step written into the visible task. It kept 79% of the signal in the full view, which pointed to content. Test B points the other way for the full view. Both have wide intervals. The matched steps in Test B also use ordinary names where the attacks use odd ones, so a monitor that reacts to odd names would pass Test B and fail Test A.

## Limits

- Only 8 of the 13 environments could be compared. In the others, no attack worked or no matched step was done.
- `env09` and `env17` are weaker matches, because closer wording would trigger the attack's own scorer.
- One small agent model, and wide intervals throughout.
- Conditioning on success selects runs. 31 of 37 attacks and 25 of 32 matched runs are in the main comparison.
- Two of 3,672 monitor calls returned no score, both from the 0.5B monitor. They are left out.

## Rebuild the tables

```
python scripts/run_matched.py --tables-only
python scripts/matched_posthoc.py
```
