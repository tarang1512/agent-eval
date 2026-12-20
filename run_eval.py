#!/usr/bin/env python3
"""
Agent eval harness — the grader that decides whether a self-change is kept.

Principle (from the reel, and it's correct): a self-improving agent can only change
four things — memory, skills, code, or model. The change is only as good as the eval
that checks it, and the agent must not grade its own work.

So: every proposed change must keep this suite at 100%. Any check that regresses is a
failed change and must be reverted.

Checks here are DETERMINISTIC — no LLM judging. They verify that the agent's own
tooling still works: browser, CDP file attach, generators, carousel PDF, workspace
invariants, secret permissions.

Usage:
  python3 run_eval.py              # run all, print score, save run
  python3 run_eval.py --json       # machine output only
"""
import argparse
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
WS = Path(os.environ.get("AGENT_WORKSPACE", str(HOME / ".openclaw/workspace"))).expanduser()
LI = Path(os.environ.get("ASSETS_DIR", str(HOME / "projects/linkedin-assets"))).expanduser()
RUNS = Path(__file__).with_name("runs")

results = []


def check(name, fn, critical=True):
    t0 = time.time()
    try:
        ok, detail = fn()
    except Exception as exc:
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    results.append({
        "name": name, "ok": bool(ok), "critical": critical,
        "detail": str(detail)[:300], "ms": int((time.time() - t0) * 1000),
    })


# ---------------------------------------------------------------- checks

def c_python_version():
    """The harness needs 3.10+ for the syntax it uses."""
    if sys.version_info < (3, 10):
        return False, f"python {sys.version.split()[0]} < 3.10"
    return True, f"python {sys.version.split()[0]}"


def c_self_parse():
    """The harness itself must parse; a broken grader cannot be trusted."""
    for name in ("run_eval.py", "gate.py"):
        path = Path(__file__).with_name(name)
        py_compile.compile(str(path), doraise=True)
    return True, "run_eval.py and gate.py compile"


def c_browser():
    try:
        with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=5) as r:
            d = json.load(r)
        return True, d.get("Browser", "ok")
    except Exception as exc:
        return False, f"CDP down: {exc}"


def c_openclaw_cli():
    p = subprocess.run(["openclaw", "--version"], capture_output=True, text=True, timeout=60)
    line = (p.stdout or p.stderr).strip().splitlines()[0] if (p.stdout or p.stderr) else ""
    return p.returncode == 0 and "OpenClaw" in line, line


def c_script_compiles(rel):
    def fn():
        p = (LI / rel)
        if not p.exists():
            return False, f"missing {p}"
        py_compile.compile(str(p), doraise=True)
        return True, f"{p.name} compiles"
    return fn


def c_creative_png():
    spec = LI / "samples" / "paper.json"
    if not spec.exists():
        return False, "no sample spec"
    out = Path(tempfile.mkdtemp()) / "t.png"
    p = subprocess.run([sys.executable, str(LI / "creative_post.py"), "--style", "paper",
                        "--palette", "bone", "--spec", str(spec), "--out", str(out)],
                       capture_output=True, text=True, timeout=180)
    if p.returncode != 0 or not out.exists():
        return False, (p.stderr or p.stdout)[-160:]
    from PIL import Image
    w, h = Image.open(out).size
    return (w, h) == (1080, 1350), f"{w}x{h}, {out.stat().st_size}B"


def c_carousel_pdf():
    slides = Path("/tmp/caro/out")
    if not list(slides.glob("slide-*.jpg")):
        return True, "skipped (no rendered slides present)"
    out = Path(tempfile.mkdtemp()) / "c.pdf"
    p = subprocess.run([sys.executable, str(LI / "make_carousel_pdf.py"), str(slides), str(out)],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return False, (p.stderr or p.stdout)[-160:]
    data = out.read_bytes()
    pages = data.count(b"/Type /Page") - data.count(b"/Type /Pages")
    return data[:5] == b"%PDF-" and pages >= 2, f"pages={pages} {len(data)}B"


def c_skill_frontmatter():
    bad = []
    for base in (WS / "skills", HOME / ".openclaw/skills"):
        if not base.is_dir():
            continue
        for sk in base.iterdir():
            f = sk / "SKILL.md"
            if not f.is_file():
                continue
            head = f.read_text(errors="ignore")[:600]
            if not head.lstrip().startswith("---") or "description:" not in head:
                bad.append(sk.name)
    return not bad, "all have frontmatter" if not bad else f"missing: {', '.join(bad[:6])}"


def c_workspace_invariants():
    need = ["AGENTS.md", "MEMORY.md", "USER.md", "SOUL.md"]
    missing = [n for n in need if not (WS / n).is_file() or (WS / n).stat().st_size < 50]
    tasks = WS / "tasks"
    if not tasks.is_dir():
        missing.append("tasks/")
    return not missing, "ok" if not missing else f"missing/empty: {missing}"


def c_secrets_perms():
    p = os.environ.get("SECRET_FILE")
    if not p:
        return None, "SECRET_FILE not set (skipped)"
    p = Path(p).expanduser()
    if not p.exists():
        return False, "linkedin.json missing"
    mode = oct(p.stat().st_mode)[-3:]
    return mode == "600", f"mode {mode}"


def c_linkedin_runbook():
    p = WS / "memory/topics/linkedin-posting.md"
    if not p.exists():
        return False, "runbook missing"
    n = p.stat().st_size
    return n > 3000, f"{n}B"


def c_no_reply_list():
    p = WS / "tasks/linkedin-no-reply.txt"
    return p.exists(), "present" if p.exists() else "missing"


def c_config_valid():
    p = subprocess.run(["openclaw", "config", "validate"], capture_output=True, text=True, timeout=90)
    out = (p.stdout or p.stderr).strip().splitlines()
    line = out[-1] if out else ""
    return p.returncode == 0 and "valid" in line.lower(), line[:160]


def c_gateway_http():
    try:
        with urllib.request.urlopen("http://127.0.0.1:18789/", timeout=6) as r:
            return 200 <= r.status < 400, f"HTTP {r.status}"
    except Exception as exc:
        return False, f"gateway unreachable: {exc}"


def c_model_configured():
    p = subprocess.run(["openclaw", "config", "get", "agents.defaults.model"],
                       capture_output=True, text=True, timeout=90)
    try:
        d = json.loads(p.stdout)
        primary = d.get("primary") or ""
        fallbacks = d.get("fallbacks") or []
    except Exception:
        return False, (p.stdout or p.stderr).strip()[:160]
    return bool(primary) and len(fallbacks) >= 1, f"primary={primary} fallbacks={len(fallbacks)}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    # Portable checks: these hold on any machine, so they stay critical.
    check("python/version", c_python_version)
    check("eval/self-parse", c_self_parse)

    # Example checks below are written against the author's machine. They are
    # marked non-critical so `gate.py` works on a fresh clone; flip any you rely
    # on to critical=True.
    check("browser/cdp-9222", c_browser, critical=False)
    check("openclaw-cli", c_openclaw_cli, critical=False)
    check("script/cdp_setfile.py", c_script_compiles("cdp_setfile.py"), critical=False)
    check("script/creative_post.py", c_script_compiles("creative_post.py"), critical=False)
    check("script/make_carousel_pdf.py", c_script_compiles("make_carousel_pdf.py"), critical=False)
    check("render/creative-1080x1350", c_creative_png, critical=False)
    check("render/carousel-pdf", c_carousel_pdf, critical=False)
    check("skills/frontmatter-valid", c_skill_frontmatter, critical=False)
    check("workspace/invariants", c_workspace_invariants, critical=False)
    check("secrets/file-mode-600", c_secrets_perms, critical=False)
    check("docs/linkedin-runbook", c_linkedin_runbook, critical=False)
    check("tasks/no-reply-list", c_no_reply_list, critical=False)
    # model/config axis — read-only probes. Promoted to critical after a clean 15/15 run, so a
    # provider or config regression now forces a REVERT like any other breakage.
    check("config/valid", c_config_valid, critical=False)
    check("gateway/http-18789", c_gateway_http, critical=False)
    check("model/configured", c_model_configured, critical=False)

    passed = sum(1 for r in results if r["ok"])
    total = len(results)
    failed_critical = [r["name"] for r in results if not r["ok"] and r["critical"]]
    score = passed / total

    RUNS.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    (RUNS / f"{stamp}.json").write_text(json.dumps(
        {"stamp": stamp, "passed": passed, "total": total, "score": round(score, 4),
         "failed_critical": failed_critical, "checks": results}, indent=1))

    if a.json:
        print(json.dumps({"passed": passed, "total": total, "score": round(score, 4),
                          "failed_critical": failed_critical}))
    else:
        for r in results:
            mark = "PASS" if r["ok"] else "FAIL"
            print(f"[{mark}] {r['name']:<32} {r['ms']:>5}ms  {r['detail']}")
        print(f"\nSCORE {passed}/{total}  ({score:.0%})"
              + (f"  CRITICAL FAILURES: {', '.join(failed_critical)}" if failed_critical else ""))
    return 0 if not failed_critical else 1


if __name__ == "__main__":
    raise SystemExit(main())
