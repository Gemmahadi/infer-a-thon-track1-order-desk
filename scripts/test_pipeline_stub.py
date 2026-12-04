"""Pipeline wiring test with a stub SIE client (no server calls).

Validates everything except real SIE matching: parse -> match (stubbed
vectors: the alias-matched SKU wins) -> decide -> Gemini explain/translate
-> guard -> approval gate -> stock decrement -> order record.
Run: ../sie-venv/bin/python scripts/test_pipeline_stub.py
"""
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "agent"))

from db import init_db, connect  # noqa: E402
from pipeline import OrderDesk  # noqa: E402


class StubSIE:
    """Deterministic fake SIE: embeddings from a hash, rerank that agrees
    with the alias/keyword signal, extract empty, guard safe."""

    def __init__(self, skus):
        self.skus = skus

    def _vec(self, text):
        h = hashlib.sha256(text.encode()).digest()
        return np.array([b / 255.0 for b in h[:16]] * 24, dtype=np.float64)

    def encode(self, text):
        return self._vec(text)

    def rerank(self, query, docs):
        # score docs by shared-word overlap with the query (deterministic)
        q = set(query.lower().split())
        out = []
        for i, d in enumerate(docs):
            overlap = len(q & set(d.lower().split()))
            out.append({"item_id": f"item-{i}", "score": float(overlap),
                        "rank": 0})
        out.sort(key=lambda s: -s["score"])
        for r, s in enumerate(out):
            s["rank"] = r
        return out

    def extract(self, text, labels):
        return []

    def guard(self, text):
        return {"safe": True, "score": 0.0, "label": "safe"}

    def healthy(self):
        return True


def main():
    init_db()
    conn = connect()
    from db import all_skus
    skus = all_skus(conn)
    desk = OrderDesk(sie=StubSIE(skus))
    # stub encode is hash-based, so cosine matching is meaningless; the
    # matcher will fall back to alias confirmation (cosine threshold with
    # alias = 0.20). Force the stub to make alias SKUs win by monkeypatching
    # the matcher to trust the alias outright for this wiring test.
    import match as match_mod
    orig_match = desk.matcher.match

    def stub_match(mention, alias_sku=None):
        if alias_sku:
            sku = next(s for s in skus if s["code"] == alias_sku)
            return {"sku": sku, "best_code": alias_sku, "cosine": 0.9,
                    "rerank_score": 5.0, "rerank_margin": 2.0,
                    "rerank_agrees": True, "alias_hit": True,
                    "method": "stub", "confident": True, "candidates": []}
        return {"sku": None, "best_code": None, "cosine": 0.05,
                "rerank_score": -1.0, "rerank_margin": 0.0,
                "rerank_agrees": True, "alias_hit": False,
                "method": "stub", "confident": False, "candidates": []}

    desk.matcher.match = stub_match

    cases = [
        ("C1", "text",
         "Bhaiya, Maggi 12 wala box 2 chahiye aur Parle-G 20 packet bhi",
         "CUST-001", True, "approved", "accept"),
        ("C5", "text", "Bhaiya, woh wala biscuit 2 dabba bhej do",
         "CUST-001", False, "needs_clarification", "needs_clarification"),
        ("C6", "text", "Surf Excel 1kg 20 pack aur Tata Salt 1kg 30 packet",
         "CUST-002", False, "hold", "hold"),
    ]
    fails = 0
    for cid, kind, text, cust, approve, want_status, want_dec in cases:
        rec = desk.process(cid, kind, text, cust, approve=approve)
        ok = rec["status"] == want_status and rec["decision"] == want_dec
        print(f"{cid}: status={rec['status']} decision={rec['decision']} "
              f"lang={rec['language']} guard={rec['guard_passed']} "
              f"{'PASS' if ok else 'FAIL'}")
        print(f"   reply: {rec['reply'][:160]}")
        print(f"   lines: {[(l['code'], l['qty_ordered']) for l in rec['lines']]}")
        if not ok:
            fails += 1
    # stock check: C1 approved -> BOX12 120->118, PARLEG 600->580
    row = conn.execute("SELECT stock FROM skus WHERE code='MAG-2MIN-BOX12'"
                       ).fetchone()
    assert row["stock"] == 118, row
    row = conn.execute("SELECT stock FROM skus WHERE code='PARLEG-200G'"
                       ).fetchone()
    assert row["stock"] == 580, row
    print("stock decremented correctly after approval")
    print("STUB TEST:", "ALL PASS" if fails == 0 else f"{fails} FAILURES")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
