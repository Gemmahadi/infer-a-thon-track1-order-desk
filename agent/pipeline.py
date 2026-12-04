"""Order-desk pipeline: intake -> SIE -> rules -> Gemini -> guard -> gate.

Stages (each recorded in the trace):
  1. intake: text, voice note (wav/mp3), chit photo (png/jpg) or PDF.
  2. SIE transcription (voice) / SIE docling OCR (image/PDF) -> raw text.
  3. buyer-language detection (hi / hinglish / en).
  4. deterministic parse -> candidate lines (qty + mention).
  5. SIE GLiNER extraction as supporting evidence (recorded, never sole
     source for a quantity or an item).
  6. SIE embed+rerank match of every mention against the catalog.
  7. rule engine decides (accept / partly_fill / hold /
     needs_clarification / unknown) — authoritative.
  8. Gemini explains the decision (facts only) and translates the reply
     into the buyer's language.
  9. guard (SIE gliguard + deterministic rules) checks every outbound
     message; failures fall back to a safe message.
 10. approval gate: accept/partly_fill orders bind money, so they wait
     for a human. `approve=True` in the harness simulates that approval
     and is recorded as simulated; the demo UI has a real Approve button.
     Stock is decremented ONLY after approval.

Output: one JSON record per order + one JSONL audit line per stage.
"""
import json
import os
import time

from db import connect, get_customer, all_skus
from sie_client import SIEClient, SIEUnavailable
from parse import parse_order_text
from match import CatalogMatcher
from language import detect_language
from rules import decide, order_id, record_order
from guard import check_outbound, FALLBACK_EN
from llm import explain_decision, translate_reply, GeminiUnavailable

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIT_PATH = os.path.join(HERE, "..", "results", "audit.jsonl")


def _audit(record):
    os.makedirs(os.path.dirname(AUDIT_PATH), exist_ok=True)
    record = dict(record)
    record.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
    with open(AUDIT_PATH, "a") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _transcript_cache():
    """Phase-1 voice transcripts, keyed by audio basename.

    Set TRACK1_TRANSCRIPT_CACHE to a JSON file {basename: {text, language}}.
    Empty dict when unset/absent — the pipeline then transcribes live.
    """
    path = os.environ.get("TRACK1_TRANSCRIPT_CACHE", "")
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001 - a bad cache must not break the run
        return {}


def _whole_floats(obj):
    """Recursively turn whole-number floats (830.0) into ints (830)."""
    if isinstance(obj, dict):
        return {k: _whole_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_whole_floats(v) for v in obj]
    if isinstance(obj, float) and obj == int(obj):
        return int(obj)
    return obj


class OrderDesk:
    def __init__(self, db_path=None, sie=None, audit=True):
        self.conn = connect(db_path) if db_path else connect()
        self.skus = all_skus(self.conn)
        self.sie = sie if sie is not None else SIEClient()
        self.matcher = CatalogMatcher(self.sie, self.skus)
        self.audit = audit

    def _log(self, case_id, stage, data):
        if self.audit:
            _audit({"case": case_id, "stage": stage, **data})

    def _to_text(self, case_id, kind, payload):
        """Stage 1-2: turn any input into raw text. Returns (text, meta)."""
        meta = {}
        if kind == "text":
            return payload, {"input_kind": "text"}
        if kind == "voice":
            cache = _transcript_cache()
            base = os.path.basename(payload)
            if base in cache:
                # Phase-1 transcript (see scripts/run_tests.py): the voice
                # note WAS transcribed in phase 1; the transcript is reused
                # here because this VM cannot hold whisper (~3.2 GB fp32)
                # and the other models in RAM at once.
                entry = cache[base]
                meta = {"input_kind": "voice", "language": entry.get("language"),
                        "transcribe_source": entry.get(
                            "transcribe_source", "cached-phase1"),
                        "transcribe_model": "openai/whisper-large-v3-turbo"}
                self._log(case_id, "transcribe", meta)
                return entry["text"], meta
            # SIE first when RAM allows, else the local faster-whisper
            # fallback (see agent/local_asr.py). The fallback is recorded.
            from local_asr import transcribe_voice
            res, meta = transcribe_voice(self.sie, payload, language="hi")
            meta = {"input_kind": "voice", "language": res.get("language"),
                    **meta}
            self._log(case_id, "transcribe", meta)
            return res["text"], meta
        if kind in ("image", "pdf"):
            t0 = time.time()
            res = self.sie.ocr(payload)
            meta = {"input_kind": kind, "ocr_seconds": res["seconds"],
                    "ocr_chars": len(res["markdown"])}
            self._log(case_id, "ocr", meta)
            return res["markdown"], meta
        raise ValueError(f"unknown input kind: {kind}")

    def process(self, case_id, kind, payload, customer_id, approve=False):
        """Run one order through the full pipeline. Returns the JSON record."""
        t_start = time.time()
        customer = get_customer(self.conn, customer_id)
        if customer is None:
            raise ValueError(f"unknown customer {customer_id}")
        self._log(case_id, "intake",
                  {"kind": kind, "customer_id": customer_id})

        text, meta = self._to_text(case_id, kind, payload)
        lang = detect_language(text)
        self._log(case_id, "language", {"language": lang, "text": text[:500]})

        parsed = parse_order_text(text, self.skus,
                                  customer_name=customer["name"])
        skipped = [p for p in parsed if p.get("skipped")]
        parsed = [p for p in parsed if not p.get("skipped")]
        self._log(case_id, "parse", {"lines": parsed, "skipped": skipped})

        # SIE GLiNER: supporting evidence only.
        try:
            entities = self.sie.extract(
                text, ["item", "quantity", "price", "date", "customer"])
        except SIEUnavailable:
            entities = []
        self._log(case_id, "sie_extract", {"entities": entities})

        lines, unclear = [], []
        for p in parsed:
            if p["qty"] is None and p["alias_sku"] is None:
                # No quantity and no item mention: a greeting, a header
                # fragment ("Karol Bagh"), a signature -- not an order
                # line and not something to ask about. (A segment WITH an
                # alias but no qty IS unclear: we know the item, not how
                # many -- that still goes to `unclear` below.)
                self._log(case_id, "skipped-fragment",
                          {"segment": p["segment"]})
                continue
            if p["qty"] is None:
                unclear.append({"segment": p["segment"],
                                "reason": "no_quantity_found"})
                continue
            m = self.matcher.match(p["mention"], alias_sku=p["alias_sku"])
            self._log(case_id, "match",
                      {"mention": p["mention"], **{k: v for k, v in m.items()
                                                   if k != "candidates"},
                       "candidates": m["candidates"]})
            if not m["confident"]:
                unclear.append({"segment": p["segment"],
                                "reason": "item_not_matched",
                                "best_code": m["best_code"],
                                "cosine": m["cosine"]})
                continue
            sku = next(s for s in self.skus if s["code"] == m["sku"]["code"])
            lines.append({"sku": sku, "qty": p["qty"],
                          "match_confidence": m["cosine"],
                          "mention": p["mention"]})

        decision = decide(customer, lines, self.conn)
        if unclear:
            decision["decision"] = "needs_clarification"
            decision["reason"] = "unmatched_or_missing_item"
            decision["unclear"] = unclear
        self._log(case_id, "decide",
                  {"decision": decision["decision"],
                   "reason": decision["reason"],
                   "facts": decision["facts"]})

        # Gemini explains (facts only), then translates to buyer language.
        # Whole-number floats are sent as ints so replies say "Rs 830",
        # not "Rs 830.0".
        facts = decision["facts"]
        facts["decision"] = decision["decision"]
        facts["reason"] = decision["reason"]
        facts = _whole_floats(facts)
        try:
            explanation_en = explain_decision(facts, "English")
            reply = (translate_reply(explanation_en, lang)
                     if lang != "en" else explanation_en)
            llm_ok = True
        except GeminiUnavailable as exc:
            reply = FALLBACK_EN
            explanation_en = FALLBACK_EN
            llm_ok = False
            self._log(case_id, "llm_failed", {"error": str(exc)})
        self._log(case_id, "reply", {"reply": reply, "llm_ok": llm_ok})

        ok, guard_report = check_outbound(self.sie, reply, facts)
        self._log(case_id, "guard", {"passed": ok, **guard_report})
        if not ok:
            reply = FALLBACK_EN
            self._log(case_id, "guard_fallback", {"reply": reply})

        oid = order_id()
        status = decision["decision"]
        if status in ("accept", "partly_fill"):
            if approve:
                # human approval (simulated in harness, real button in UI)
                for ln in decision["lines"]:
                    self.conn.execute(
                        "UPDATE skus SET stock = stock - ? WHERE code = ?",
                        (ln["qty_filled"], ln["code"]))
                self.conn.commit()
                record_order(self.conn, oid, customer_id, "approved",
                             decision["facts"]["fillable_total_inr"],
                             {"decision": decision, "reply": reply,
                              "approval": "simulated-human"})
                status = "approved"
                self._log(case_id, "approve",
                          {"order_id": oid, "approval": "simulated-human"})
            else:
                record_order(self.conn, oid, customer_id, "awaiting_approval",
                             decision["facts"]["fillable_total_inr"],
                             {"decision": decision, "reply": reply})
                status = "awaiting_approval"
                self._log(case_id, "awaiting_approval", {"order_id": oid})
        else:
            record_order(self.conn, oid, customer_id, status,
                         decision["facts"].get("fillable_total_inr", 0.0),
                         {"decision": decision, "reply": reply})

        record = {
            "case": case_id,
            "order_id": oid,
            "status": status,
            "decision": decision["decision"],
            "reason": decision["reason"],
            "customer": {"id": customer["id"], "name": customer["name"]},
            "language": lang,
            "input": meta,
            "raw_text": text,
            "lines": decision["lines"],
            "unclear": decision.get("unclear", []),
            "totals": {
                "total_inr": decision["facts"]["total_inr"],
                "fillable_total_inr": decision["facts"]["fillable_total_inr"],
                "credit_after_inr": decision["facts"]["credit_after_inr"],
                "credit_headroom_inr": decision["facts"]["credit_headroom_inr"],
            },
            "reply": reply,
            "guard_passed": ok,
            "seconds": round(time.time() - t_start, 1),
        }
        self._log(case_id, "done", {"status": status,
                                     "seconds": record["seconds"]})
        return record
