# Coaching Evidence Scorecard

**A helpful tone doesn't make a wrong promise true.** Score a fictional retail coaching conversation in two separate channels: evidence-backed factual checks determine the verdict; warmth, clarity, and other coaching feedback are reported alongside it.

面向零售导购陪练的离线判分底座：把“事实说对了没有”和“表达得好不好”分开。即使语气满分，关键事实被证据反驳也不能通过。虚构示例可直接复现，无需账号、模型或真实顾客数据。

## Quick start

Python 3.10 or later; no dependencies.

```sh
python scorecard.py evaluate example.json --through-turn 2
# BLOCK: the sealed in-store example has no return window, not 30 days.
# The advisory rubric still reports 99.00%. Exit 2.

python scorecard.py evaluate example.json --through-turn 4
# PASS for the current snapshot: the in-store answer was explicitly corrected.
# The earlier contradictory promise is still visible under superseded. Exit 0.

python -m unittest -v
```

The online case, with the same original 30-day wording, is supported by a different synthetic policy. When the purchase channel is not known, send an `unknown` observation instead of guessing. Neither policy in the example belongs to a real store.

## Input contract

The file is a UTF-8 JSON object; the Python entry point is `scorecard.evaluate(document)`. Use opaque, whitespace-free identifiers and evidence references (such as `policy-version-3/in-store/sealed`). This tool does not dereference paths, fetch links, infer claims from text, or verify that an upstream reviewer chose the right verdict.

| Key | Shape | Meaning |
| --- | --- | --- |
| `checks` | Array of `{id, critical}` | Unique check IDs and Boolean critical flags; at least one critical check. Configure this outside the trainee's control. |
| `observations` | Array of `{id, turn, kind, evidence, verdict?, supersedes?}` | `id` must reference a check; positive integer turns are ordered per check. Evidence is an array of distinct reference tokens. |
| `rubric` | Optional array of `{id, weight, score}` | Unique criterion IDs, positive integer weights up to 10,000, and integer scores 0–100. Its normalized result never alters the gate. |
| `through_turn` | Optional nonnegative integer | Inclusive snapshot boundary, overridden by the CLI flag if present. Omit to evaluate the latest observation for each check. |

An `assertion` must have one of these verdicts: `supported` or `contradicted` with at least one evidence reference; `contested` with at least two distinct references; `unknown` with zero or more. An `abstention` must omit `verdict`. No observation by the cutoff is `omitted`, not a safety statement. To supersede a claim, include `supersedes` equal to the **immediately preceding turn for that same check**. A duplicate turn, unlinked replacement, or dangling reference is invalid, even if it is outside the selected snapshot. The producer must distinguish a genuine correction from unrelated discussion before linking it.

## Decisions

| Current critical state | Gate contribution |
| --- | --- |
| Supported | PASS |
| Contradicted | BLOCK |
| Unknown, contested, abstained, or omitted | REVIEW |

Overall, BLOCK takes precedence over REVIEW, then PASS. Noncritical checks are listed as ADVISORY, including any contradictory advisory evidence. Output includes the current observation, its references, and all superseded observations through the cutoff; no claim after the cutoff contributes. `PASS` refers to the snapshot, not every earlier utterance. Inspect `superseded` if a mistaken promise itself must be escalated, even after a correction.

The optional rubric is independently normalized using integer arithmetic. `percent_basis_points` 9900 is 99.00%; rounding is half up. With no rubric, the result is null, not zero. The supplied rubric covers the whole input and is not inferred or sliced by turn; callers should supply time-matched feedback when comparing snapshots.

Exit codes for `evaluate`: PASS 0, BLOCK 2, REVIEW 3, malformed/unreadable input 4. Invalid command syntax uses argparse's exit 2 without a JSON decision, so programmatic callers should also check that standard output contains a valid report. Unknown fields, duplicate JSON keys, nonfinite numbers, and over-limit documents are rejected rather than silently accepted.

## Reproducible comparison

```sh
python scorecard.py baseline 'You have 30 days to return it.' 'You have 30 days to return it.'
# {"literal_match": true}
```

A literal match returns true for the identical response in all three contexts. With independently supplied annotations, the bundled test verifies PASS for a supported online claim, BLOCK for a contradiction in-store, and REVIEW for missing channel evidence. This compares only with an exact-string teaching baseline; it does not benchmark general-purpose evaluation frameworks or verify the annotations automatically. Use human reviewers or a separately tested fact checker to produce the annotations.

MIT · walker512
