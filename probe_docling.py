"""Probe SIE docling OCR (image chit + PDF purchase order).

Run AFTER the whisper probe finishes (models load one at a time — the VM
cannot hold whisper + docling + the small models in RAM at once).
Writes probe_docling_result.json next to this script.
"""
import json
import os
import sys
import time

for _v in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
           "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY"):
    os.environ.pop(_v, None)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "agent"))

from sie_client import SIEClient

HERE = os.path.dirname(os.path.abspath(__file__))
client = SIEClient()
result = {"model": "docling", "attempts": []}

for name in ("chit_case3.png", "po_case4.pdf"):
    path = os.path.join(HERE, "demo", "inputs", name)
    entry = {"file": name, "attempts": []}
    for attempt in range(1, 4):
        t0 = time.time()
        try:
            print(f"[{name} attempt {attempt}] OCR {path}", flush=True)
            out = client.ocr(path)
            dt = time.time() - t0
            print(f"[{name}] OK in {dt:.1f}s, {len(out['markdown'])} chars",
                  flush=True)
            print(out["markdown"][:800], flush=True)
            entry["attempts"].append({"n": attempt, "seconds": round(dt, 1),
                                      "status": "ok"})
            entry["markdown"] = out["markdown"]
            entry["status"] = "ok"
            break
        except Exception as exc:  # noqa: BLE001 - record and retry
            dt = time.time() - t0
            print(f"[{name} attempt {attempt}] FAILED after {dt:.1f}s: {exc}",
                  flush=True)
            entry["attempts"].append({"n": attempt, "seconds": round(dt, 1),
                                      "status": "failed",
                                      "error": str(exc)[:400]})
            entry["status"] = "failed"
            time.sleep(15)
    result[name] = entry

with open(os.path.join(HERE, "probe_docling_result.json"), "w") as f:
    json.dump(result, f, indent=2, ensure_ascii=False)
print("WROTE probe_docling_result.json", flush=True)
