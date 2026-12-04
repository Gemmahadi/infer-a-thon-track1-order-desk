"""Rule engine: stock + credit + payment history decide the order.

The rule engine is AUTHORITATIVE. Gemini only explains the decision in
the buyer's language — it never changes it. Every decision carries the
facts it was based on, so the explanation can be checked.

Decisions: accept | partly_fill | hold | needs_clarification | unknown.
- hold: credit limit would be exceeded, or a late payer orders on credit
  above the advance-payment bar.
- partly_fill: some line has less stock than ordered (fill what is there).
- needs_clarification: an item could not be matched, or no quantity found.
- unknown: no order lines could be parsed at all.
"""
import json
from datetime import date

ADVANCE_BAR_INR = 5000  # late payers must pay in advance above this


def decide(customer, lines, conn):
    """`lines`: list of {sku, qty, unit_price, match_confidence, mention}.

    Returns a decision dict with per-line outcomes, totals, and facts.
    Does NOT mutate stock (that happens only after human approval).
    """
    facts = {
        "customer": customer["name"],
        "customer_id": customer["id"],
        "credit_limit_inr": customer["credit_limit_inr"],
        "outstanding_inr": customer["outstanding_inr"],
        "late_payments": customer["late_payments"],
    }
    out_lines = []
    total = 0.0
    fill_total = 0.0
    blocked = []
    for ln in lines:
        sku = ln["sku"]
        qty = ln["qty"]
        stock = sku["stock"]
        if stock <= 0:
            fill_qty, note = 0, "out_of_stock"
        elif stock >= qty:
            fill_qty, note = qty, "full"
        else:
            fill_qty, note = stock, "partial_stock"
        line_total = round(fill_qty * sku["price_inr"], 2)
        fill_total += line_total
        total += round(qty * sku["price_inr"], 2)
        out_lines.append({
            "code": sku["code"],
            "name": sku["name"],
            "pack": sku["pack"],
            "qty_ordered": qty,
            "qty_filled": fill_qty,
            "unit_price_inr": sku["price_inr"],
            "line_total_inr": line_total,
            "stock_available": stock,
            "fill_note": note,
            "match_confidence": ln.get("match_confidence"),
        })
        if note != "full":
            blocked.append(note)
    facts["lines"] = out_lines
    facts["total_inr"] = round(total, 2)
    facts["fillable_total_inr"] = round(fill_total, 2)
    facts["credit_after_inr"] = round(
        customer["outstanding_inr"] + fill_total, 2)
    facts["credit_headroom_inr"] = round(
        customer["credit_limit_inr"] - customer["outstanding_inr"], 2)

    if not lines:
        return {"decision": "unknown", "reason": "no_order_lines",
                "facts": facts, "lines": out_lines}
    if any(ln.get("needs_clarification") for ln in lines):
        return {"decision": "needs_clarification",
                "reason": "unmatched_or_missing_item",
                "facts": facts, "lines": out_lines}
    if facts["credit_after_inr"] > customer["credit_limit_inr"]:
        return {"decision": "hold", "reason": "credit_limit_exceeded",
                "facts": facts, "lines": out_lines}
    if (customer["late_payments"] >= 2
            and fill_total > ADVANCE_BAR_INR):
        return {"decision": "hold", "reason": "late_payer_advance_required",
                "facts": facts, "lines": out_lines}
    if any(ln["fill_note"] == "out_of_stock" for ln in out_lines):
        return {"decision": "partly_fill", "reason": "some_lines_out_of_stock",
                "facts": facts, "lines": out_lines}
    if any(ln["fill_note"] == "partial_stock" for ln in out_lines):
        return {"decision": "partly_fill", "reason": "partial_stock",
                "facts": facts, "lines": out_lines}
    return {"decision": "accept", "reason": "stock_and_credit_ok",
            "facts": facts, "lines": out_lines}


def order_id(prefix="ORD"):
    return f"{prefix}-{date.today().strftime('%Y%m%d')}-{os_urandom_suffix()}"


def os_urandom_suffix():
    import os as _os
    return _os.urandom(3).hex().upper()


def record_order(conn, order_id_, customer_id, status, total, payload):
    conn.execute(
        "INSERT INTO orders VALUES (?,?,?,?,?,?)",
        (order_id_, customer_id, status, total,
         date.today().isoformat(), json.dumps(payload, ensure_ascii=False)))
    conn.commit()
