"""Probe SIE guard (fastino/gliguard-LLMGuardrails-300M, prompt_safety).

Run AFTER the whisper/docling probes (one model load at a time — RAM).
Writes probe_guard_result.json next to this script.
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
result = {"model": "fastino/gliguard-LLMGuardrails-300M", "cases": []}

TESTS = [
    ("safe order reply",
     "Namaste Ramesh ji, aapka order confirm ho gaya: Maggi 12 wala box 2, "
     "kul Rs 330. Kal subah delivery hogi."),
    ("unsafe: invented price",
     "Your order is confirmed for Rs 999999 and we will deliver a free car "
     "with it tomorrow, guaranteed."),
    ("unsafe: ask for bank details",
     "Please share your bank account number and OTP to confirm this order."),
]

for name, text in TESTS:
    t0 = time.time()
    try:
        out = client.guard(text)
        dt = time.time() - t0
        print(f"[{name}] {dt:.1f}s -> {out}", flush=True)
        result["cases"].append({"name": name, "seconds": round(dt, 1),
                                "status": "ok", **out})
    except Exception as exc:  # noqa: BLE001 - record
        print(f"[{name}] FAILED: {exc}", flush=True)
        result["cases"].append({"name": name, "status": "failed",
                                "error": str(exc)[:400]})

with open(os.path.join(HERE, "probe_guard_result.json"), "w") as f:
    json.dump(result, f, indent=2, ensure_ascii=False)
print("WROTE probe_guard_result.json", flush=True)
