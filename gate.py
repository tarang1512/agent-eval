#!/usr/bin/env python3
"""
Gate: decide whether a self-change is kept or reverted, using the eval suite only.

Rule: a change is kept only if the suite does not regress against the accepted baseline.
The proposer never decides — this script does, from the numbers. Critical failures always
force a revert.

  python3 gate.py                 # evaluate now, compare to baseline
  python3 gate.py --accept        # promote the current run to the accepted baseline
  python3 gate.py --log "change"  # append a ledger entry describing the change being tested

Exit codes: 0 = keep, 1 = revert required.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
BASELINE = Path(os.environ.get("EVAL_BASELINE", HERE / "baseline.json"))
LEDGER = HERE / "ledger.jsonl"
EVAL = HERE / "run_eval.py"


def run_eval() -> dict:
    p = subprocess.run([sys.executable, str(EVAL), "--json"], capture_output=True, text=True, timeout=600)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        return {"passed": 0, "total": 0, "score": 0.0,
                "failed_critical": ["eval harness crashed"], "stderr": p.stderr[-300:]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--accept", action="store_true", help="promote current run to baseline")
    ap.add_argument("--log", default="", help="describe the change under test")
    a = ap.parse_args()

    now = run_eval()

    if a.accept:
        BASELINE.write_text(json.dumps({"ts": time.time(), **now}, indent=1))
        print(f"baseline accepted: {now['passed']}/{now['total']} ({now['score']:.0%})")
        return 0

    if not BASELINE.exists():
        BASELINE.write_text(json.dumps({"ts": time.time(), **now}, indent=1))
        print(f"no baseline existed; recorded current run {now['passed']}/{now['total']} as baseline")
        return 0

    base = json.loads(BASELINE.read_text())
    regressed = now["score"] < base["score"]
    critical = bool(now["failed_critical"])

    decision = "revert" if (regressed or critical) else "keep"
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "change": a.log or None,
        "baseline_score": base["score"],
        "now_score": now["score"],
        "passed": f"{now['passed']}/{now['total']}",
        "failed_critical": now["failed_critical"],
        "decision": decision,
    }
    with LEDGER.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")

    if decision == "revert":
        print(f"REVERT: {base['score']:.0%} -> {now['score']:.0%}")
        for name in now["failed_critical"]:
            print(f"  critical failure: {name}")
        print("  undo the change, then re-run gate.py")
        return 1

    BASELINE.write_text(json.dumps({"ts": time.time(), **now}, indent=1))
    print(f"KEEP: {base['score']:.0%} -> {now['score']:.0%} (baseline updated)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
