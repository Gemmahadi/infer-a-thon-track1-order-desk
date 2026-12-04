"""Test harness for Track 1: runs the 6 demo cases end to end and checks
the expectations in demo/cases.json.

Run from track1/ with the SIE venv:
    PYTHONUNBUFFERED=1 ../sie-venv/bin/python scripts/run_tests.py

- Re-seeds the catalog DB first (fresh stock every run).
- Ensures the SIE server is up (scripts/ensure_sie.sh) before starting.
- Each case goes through the full pipeline (SIE transcribe/OCR/extract/
  embed/rerank/guard + rules + Gemini explanation/translation).
- Writes results/results.json (machine-readable) and results/results.md
  (human-readable), plus the audit trail in results/audit.jsonl.
- Exit code 0 only if every case passes every expectation.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
AGENT = os.path.join(ROOT, "agent")
sys.path.insert(0, AGENT)

from db import init_db  # noqa: E402
from pipeline import OrderDesk  # noqa: E402
from sie_client import SIEClient  # noqa: E402


def ensure_sie():
    sie = SIEClient()
    if sie.healthy():
        print("SIE already up", flush=True)
        return
    print("SIE down — starting via scripts/ensure_sie.sh ...", flush=True)
    rc = subprocess.run(
        ["bash", os.path.join(HERE, "ensure_sie.sh")]).returncode
    if rc != 0 or not sie.healthy():
        print("SIE FAILED to start", flush=True)
        raise SystemExit(2)


def check_case(case, record):
    """Return list of failures (empty = pass)."""
    exp = case["expect"]
    fails = []
    if record["decision"] != exp["decision"]:
        fails.append(f"decision: got {record['decision']}, "
                     f"want {exp['decision']}")
    if record["status"] != exp["status"]:
        fails.append(f"status: got {record['status']}, want {exp['status']}")
    if record["language"] != exp["language"]:
        fails.append(f"language: got {record['language']}, "
                     f"want {exp['language']}")
    if "reason" in exp and record["reason"] != exp["reason"]:
        fails.append(f"reason: got {record['reason']}, want {exp['reason']}")
    got_lines = {(ln["code"], ln["qty_ordered"])
                 for ln in record["lines"]}
    want_lines = {(ln["code"], ln["qty_ordered"])
                  for ln in exp.get("lines", [])}
    if got_lines != want_lines:
        fails.append(f"lines: got {sorted(got_lines)}, "
                     f"want {sorted(want_lines)}")
    if "total_inr" in exp:
        got_total = record["totals"]["total_inr"]
        if abs(got_total - exp["total_inr"]) > 0.01:
            fails.append(f"total_inr: got {got_total}, "
                         f"want {exp['total_inr']}")
    if not record["guard_passed"]:
        fails.append("guard did not pass")
    if not record["reply"] or not record["reply"].strip():
        fails.append("empty reply")
    return fails


def restart_sie():
    """Stop the SIE server (unloads whisper) and start it fresh.

    The VM cannot hold whisper (~3.2 GB fp32) and the other models in RAM at
    once, so the phased harness transcribes voice first, restarts the
    server to unload whisper, then runs the rest.
    """
    print("restarting SIE server (unload whisper)...", flush=True)
    subprocess.run(["systemctl", "stop", "sie-server-test"],
                   capture_output=True)
    time.sleep(5)
    rc = subprocess.run(
        ["bash", os.path.join(HERE, "ensure_sie.sh")]).returncode
    sie = SIEClient()
    if rc != 0 or not sie.healthy():
        print("SIE FAILED to restart", flush=True)
        raise SystemExit(2)


def phase1_transcribe(cases):
    """Transcribe all voice cases; cache transcripts.

    Uses agent/local_asr.transcribe_voice: SIE whisper first when the VM
    has enough free RAM, else the local faster-whisper-small fallback
    (recorded in the cache entry's transcribe_source). Skips work when
    the cache is newer than the audio files.
    Returns the cache path.
    """
    cache_path = os.path.join(ROOT, "results", "transcripts.json")
    voice_cases = [c for c in cases if c["kind"] == "voice"]
    if not voice_cases:
        return cache_path
    cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                cache = json.load(f)
        except Exception:  # noqa: BLE001 - rebuild a bad cache
            cache = {}
    sie = SIEClient()
    sys.path.insert(0, os.path.join(ROOT, "agent"))
    from local_asr import transcribe_voice
    changed = False
    for case in voice_cases:
        audio = os.path.join(ROOT, case["input"])
        base = os.path.basename(audio)
        if (base in cache
                and os.path.getmtime(cache_path) > os.path.getmtime(audio)):
            print(f"  transcript cache hit: {base}", flush=True)
            continue
        print(f"  phase 1: transcribing {base} ...", flush=True)
        res, meta = transcribe_voice(sie, audio, language="hi")
        print(f"    [{meta['transcribe_source']}] -> {res['text'][:120]}",
              flush=True)
        cache[base] = {"text": res["text"],
                       "language": res.get("language"),
                       "seconds": res["seconds"],
                       "transcribe_source": meta["transcribe_source"],
                       "model": ("openai/whisper-large-v3-turbo"
                                 if meta["transcribe_source"].startswith("sie")
                                 else "local-faster-whisper-small")}
        changed = True
    if changed:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    return cache_path


def main():
    single_phase = "--single-phase" in sys.argv
    t0 = time.time()
    ensure_sie()
    n_sku, n_cust = init_db()
    print(f"seeded {n_sku} SKUs, {n_cust} customers", flush=True)
    with open(os.path.join(ROOT, "demo", "cases.json")) as f:
        cases = json.load(f)["cases"]
    if single_phase:
        print("single-phase run: live SIE transcription (needs ~3.2 GB RAM "
              "free — stop other jobs first if the server gets OOM-killed)",
              flush=True)
    else:
        print("phased run: phase 1 transcribes voice with SIE whisper, "
              "then the server restarts to unload whisper before phase 2",
              flush=True)
        cache_path = phase1_transcribe(cases)
        restart_sie()
        os.environ["TRACK1_TRANSCRIPT_CACHE"] = cache_path
    desk = OrderDesk()
    results = {"cases": [], "passed": 0, "failed": 0,
               "seconds": 0.0, "sie_models": {
                   "encode": "sentence-transformers/all-MiniLM-L6-v2",
                   "rerank": "cross-encoder/ms-marco-MiniLM-L-6-v2",
                   "extract": "urchade/gliner_small-v2.1",
                   "transcribe": "openai/whisper-large-v3-turbo",
                   "ocr": "docling",
                   "guard": "fastino/gliguard-LLMGuardrails-300M",
                   "reasoning+translation": "gemini-3.5-flash-lite (custom.gemini)"}}
    for case in cases:
        print(f"\n=== {case['id']} ({case['kind']}) ===", flush=True)
        payload = case["input"]
        if case["kind"] in ("voice", "image", "pdf"):
            payload = os.path.join(ROOT, payload)
        try:
            record = desk.process(case["id"], case["kind"], payload,
                                  case["customer_id"],
                                  approve=case.get("approve", False))
        except Exception as exc:  # noqa: BLE001 - one case failing must not kill the run
            import traceback
            traceback.print_exc()
            results["cases"].append({"id": case["id"], "pass": False,
                                     "failures": [f"exception: {exc}"],
                                     "record": None})
            results["failed"] += 1
            print(f"  EXCEPTION: {exc}", flush=True)
            continue
        fails = check_case(case, record)
        ok = not fails
        results["cases"].append({"id": case["id"], "pass": ok,
                                 "failures": fails, "record": record})
        if ok:
            results["passed"] += 1
            print(f"  PASS ({record['seconds']}s) — {record['decision']} / "
                  f"{record['status']} / {record['language']}", flush=True)
        else:
            results["failed"] += 1
            for fl in fails:
                print(f"  FAIL: {fl}", flush=True)
        print(f"  reply: {record['reply'][:200]}", flush=True)
    results["seconds"] = round(time.time() - t0, 1)
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "results.json"), "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    lines = [f"# Track 1 harness — {results['passed']}/{len(cases)} passed, "
             f"{results['seconds']}s",
             "",
             "| Case | Result | Decision | Status | Language | Reply |",
             "|------|--------|----------|--------|----------|-------|"]
    for c in results["cases"]:
        r = c["record"] or {}
        rep = (r.get("reply", "") or "")[:80].replace("|", "/")
        lines.append(f"| {c['id']} | {'PASS' if c['pass'] else 'FAIL'} | "
                     f"{r.get('decision', '-')} | {r.get('status', '-')} | "
                     f"{r.get('language', '-')} | {rep} |")
        for fl in c["failures"]:
            lines.append(f"|  |  |  |  |  | FAIL: {fl} |")
    with open(os.path.join(ROOT, "results", "results.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\n{results['passed']}/{len(cases)} passed in "
          f"{results['seconds']}s", flush=True)
    return 0 if results["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
