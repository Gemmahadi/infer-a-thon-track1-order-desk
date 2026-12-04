"""Probe SIE whisper transcription (openai/whisper-large-v3-turbo).

The model (~1.6 GB) is NOT in hf-cache yet, so the first load downloads it
at ~2 MB/s and will likely hit the server's 600 s load timeout. HF Hub
downloads resume across attempts, so retry until it loads (max 5 attempts).
Writes probe_whisper_result.json next to this script.
"""
import json
import os
import sys
import time

for _v in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
           "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY"):
    os.environ.pop(_v, None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sie_sdk import SIEClient

BASE = "http://localhost:8080"
MODEL = "openai/whisper-large-v3-turbo"  # the SIE catalog's only usable STT model (see agent/sie_client.py)
AUDIO = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "demo", "inputs", "voice_case2_hindi.wav")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "probe_whisper_result.json")

client = SIEClient(BASE)
result = {"model": MODEL, "audio": AUDIO, "attempts": []}

for attempt in range(1, 6):
    t0 = time.time()
    try:
        print(f"[attempt {attempt}] transcribing {AUDIO}", flush=True)
        out = client.extract(
            MODEL,
            {"audio": AUDIO},
            options={"language": "hi"},
            provision_timeout_s=900,
        )
        dt = time.time() - t0
        print(f"[attempt {attempt}] OK in {dt:.1f}s", flush=True)
        print(json.dumps(out, default=str, ensure_ascii=False)[:2000], flush=True)
        result["attempts"].append({"n": attempt, "seconds": round(dt, 1),
                                   "status": "ok"})
        result["result"] = out if isinstance(out, dict) else {"raw": str(out)}
        result["status"] = "ok"
        break
    except Exception as exc:  # noqa: BLE001 - record and retry
        dt = time.time() - t0
        print(f"[attempt {attempt}] FAILED after {dt:.1f}s: {exc}", flush=True)
        result["attempts"].append({"n": attempt, "seconds": round(dt, 1),
                                   "status": "failed", "error": str(exc)[:500]})
        result["status"] = "failed"
        time.sleep(15)

with open(OUT, "w") as f:
    json.dump(result, f, indent=2, default=str, ensure_ascii=False)
print("WROTE", OUT, "status:", result["status"], flush=True)
