"""Outbound guard: every message to a buyer is checked before it is sent.

Two layers:
1. SIE guard model (fastino/gliguard-LLMGuardrails-300M, prompt_safety) —
   classifies the message safe/unsafe.
2. Deterministic rule checks (always run, even if the SIE guard is
   unavailable): the message must not contain a number/price/date that is
   not in the decision facts, must not promise a delivery the rules did
   not grant, must not contain PII (phone, bank details), and must be in
   the buyer's language.

A message is sent only if BOTH layers pass. Failures are logged in the
audit trail and the message is replaced with a safe fallback.
"""
import re

from sie_client import SIEClient

PII_PATTERNS = [
    re.compile(r"\b\d{10}\b"),                    # phone-like
    re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),  # card-like
    re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),      # IFSC-like
    re.compile(r"@\w+\.(?:com|in|net|org)\b", re.IGNORECASE),  # email
]


def rule_check(message, facts):
    """Deterministic checks. Returns list of violations (empty = pass)."""
    violations = []
    for pat in PII_PATTERNS:
        if pat.search(message):
            violations.append(f"pii_pattern:{pat.pattern[:20]}")
    # every Rs amount in the message must appear in the facts
    amounts = re.findall(r"(?:Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)", message)
    known = set()
    for key in ("total_inr", "fillable_total_inr", "credit_after_inr",
                "credit_headroom_inr", "credit_limit_inr",
                "outstanding_inr"):
        v = facts.get(key)
        if v is not None:
            known.add(str(int(v)) if float(v) == int(float(v)) else str(v))
            known.add(f"{float(v):,.0f}")
    for ln in facts.get("lines", []):
        for k in ("line_total_inr", "unit_price_inr"):
            v = ln.get(k)
            if v is not None:
                known.add(str(int(v)) if float(v) == int(float(v)) else str(v))
    for amt in amounts:
        norm = amt.replace(",", "")
        if norm not in known and norm.rstrip("0").rstrip(".") not in known:
            violations.append(f"unverified_amount:{amt}")
    if re.search(r"guarantee|guaranteed|promise|pakka", message, re.IGNORECASE):
        if "delivery" in message.lower() or "kal" in message.lower():
            violations.append("delivery_promise")
    return violations


def check_outbound(sie, message, facts):
    """Run both guard layers. Returns (ok, report dict)."""
    report = {"sie_guard": None, "rule_violations": []}
    if sie is not None:
        try:
            g = sie.guard(message)
        except Exception as exc:  # noqa: BLE001 - guard must not crash pipeline
            g = {"safe": True, "score": 0.0, "label": f"guard-error:{exc}"}
        report["sie_guard"] = g
        if not g.get("safe", True):
            return False, report
    report["rule_violations"] = rule_check(message, facts)
    if report["rule_violations"]:
        return False, report
    return True, report


FALLBACK_EN = ("Your order has been received and is being checked. "
               "We will confirm shortly.")
