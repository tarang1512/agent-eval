# agent-eval

A deterministic eval gate for self-modifying agents.

The idea: an agent that can rewrite its own memory, skills, code or model is only as trustworthy as the check that decides whether the change survives. If the agent grades its own work, "improved" means "changed". So this separates the two — **the proposer never decides; the numbers do.**

No LLM judging. Every check is a deterministic assertion, so the same change always produces the same verdict.

## How it works

```
run_eval.py   runs N checks, prints a score, saves runs/<timestamp>.json
gate.py       compares the newest run against baseline.json
              exit 0 = keep the change, exit 1 = revert
              --accept promotes the current run to the new baseline
              --log "<change>" appends to ledger.jsonl
```

Two rules make it useful rather than decorative:

- **Critical checks fail hard.** A regression in anything marked `critical=True` forces a revert regardless of the overall score, so you cannot trade a broken tool for three cosmetic wins.
- **Checks can be skipped honestly.** A check that depends on a file you haven't configured reports *skipped*, not *passed* — otherwise an unconfigured machine scores 100% by testing nothing.

- **The baseline only moves on purpose.** `--accept` is a deliberate act after a human reads the run, and every promotion is written to an append-only ledger.

## The checks

The suite shipped here is written against my own machine and is best read as a worked example of *what a deterministic check looks like*: compiles each script the agent generates, renders an image and asserts its dimensions, builds a carousel PDF, validates skill frontmatter, checks workspace invariants, asserts secret file permissions, verifies the gateway answers, confirms the configured model exists.

Replace them with checks that matter for your setup. The gate does not care what they assert, only whether they regress.

```python
def c_script_compiles(rel):
    """The agent writes Python; it must at least compile."""

def c_creative_png():
    """Render, then assert 1080x1350 — not 'a file exists'."""
```

The pattern that matters: assert the *property you care about* (dimensions, exit code, HTTP status, file mode), never "the file exists". Existence checks pass when output is empty.

## Requirements

Python **3.10 or newer** (the harness uses `X | Y` type unions). On macOS the system `python3` is 3.9 — use `brew install python` and run with `python3.13` or newer.

## Setup

```bash
export AGENT_WORKSPACE=~/.openclaw/workspace
export ASSETS_DIR=~/projects/linkedin-assets
export SECRET_FILE=~/.config/myapp/credentials.json   # the file whose mode you assert

python3 run_eval.py            # score
python3 gate.py                # keep or revert
python3 gate.py --accept       # promote this run to baseline
```

## Why the ledger

`ledger.jsonl` is append-only: change description, timestamp, score, verdict. When something breaks three weeks later, the ledger tells you which accepted change introduced it — which is the whole point of gating self-modification.

## Licence

MIT — see `LICENSE`.
