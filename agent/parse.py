"""Deterministic parsing of order text (the reliable backbone).

SIE GLiNER is noisy on code-mixed Hinglish/Hindi, so quantities and line
structure come from deterministic parsing here; SIE is used for what it is
good at (embeddings + rerank for item identity, extraction as supporting
evidence). Every parse step is recorded in the trace so the harness can
show exactly where each number came from.

Order of operations per segment (matters — see the notes):
  1. meta segments are skipped (headers, delivery/payment lines, greetings,
     the customer's own name) — they are not order lines.
  2. the catalog alias is matched FIRST on the raw segment, because the
     alias itself can contain a number ("Maggi 12 wala box") that is part
     of the product, not the quantity.
  3. the quantity is then read from the segment AFTER the alias is removed,
     preferring a number directly before a unit word ("20 pack", "5 बोरी")
     so pack sizes ("1kg", "70g") are never mistaken for quantities.
  4. the mention (query for SIE matching) is the alias when one matched,
     otherwise the segment minus quantity and filler words.
"""
import re

# Hindi number words (Devanagari + romanised) -> int
HINDI_NUMBERS = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "छह": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13,
    "चौदह": 14, "पंद्रह": 15, "सोलह": 16, "सत्रह": 17, "अठारह": 18,
    "उन्नीस": 19, "बीस": 20, "इक्कीस": 21, "बाईस": 22, "तेईस": 23,
    "चौबीस": 24, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50,
    "ek": 1, "do": 2, "teen": 3, "chaar": 4, "paanch": 5, "chhah": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyaarah": 11, "baarah": 12,
    "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16, "satrah": 17,
    "athaarah": 18, "unnees": 19, "bees": 20, "ikkees": 21, "baaees": 22,
    "teeis": 23, "chaubees": 24, "pachchees": 25, "tees": 30, "chaalees": 40,
    "pachaas": 50, "sau": 100,
}
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

UNIT_WORDS = (r"packets?|packs?|boxes|box|bags?|bori|boriyan|dabba|dabbe|"
              r"pieces?|pcs|bottles?|tubes?|jars?|tins?|cartons?|"
              r"बॉक्स|पैकेट|बोरी|डब्बा|बोतल|पैक")
UNIT_QTY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:" + UNIT_WORDS + r")\b",
                         re.IGNORECASE)
# a bare number that is NOT a pack size (1kg, 70g, 250ml, 1L ...)
BARE_QTY_RE = re.compile(r"(\d+(?:\.\d+)?)(?!\s*(?:kg|g|ml|l|litre|liter)\b)",
                         re.IGNORECASE)
NUM_WORD_RE = re.compile(
    r"\b(" + "|".join(sorted(HINDI_NUMBERS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE)

META_RES = [
    re.compile(p, re.IGNORECASE) for p in [
        r"purchase order", r"^po[-\s]\d",
        # "date:" is unanchored: a comma-split header fragment can be
        # "New Delhi Date: 2026-12-04" (a document date is never an order
        # line, and the year 2026 would otherwise parse as a bogus qty).
        r"date\s*:",
        # delivery/payment/authorised are anchored: a segment that merely
        # mentions delivery mid-text (e.g. an order line) is not meta.
        r"^\s*delivery", r"^\s*payment", r"^\s*authoris",
        r"please supply", r"following items",
        r"^\s*(namaste|hello|hi)[,\s]*$",
        r"^\s*(bhaiya|bhai|sahab|ji)[,\s]*$",
        # Devanagari greetings (the C2 voice note starts with one).
        r"^\s*(नमस्ते|नमस्कार|हैलो|हाय)[,\s।]*$",
    ]
]

FILLER = {
    "chahiye", "mujhe", "bhejo", "bhej", "do", "dena", "kar", "karo",
    "kal", "subah", "baje", "aaj", "please", "bhaiya", "namaste", "aur",
    "and", "ke", "ki", "ka", "hai", "hain", "bhi", "karo", "dena", "theek",
    "jaldi", "parso", "udhar", "baaki", "hisab", "chahiyen",
}


def _normalize_digits(text):
    return text.translate(DEVANAGARI_DIGITS)


def extract_quantity(segment):
    """Quantity in a segment. Prefers number+unit ('20 pack', '5 बोरी'),
    then Hindi number words, then a bare number that is not a pack size.
    Returns (qty:int|None, source:str)."""
    seg = _normalize_digits(segment)
    m = UNIT_QTY_RE.search(seg)
    if m:
        try:
            return int(float(m.group(1))), "number+unit"
        except ValueError:
            pass
    m = NUM_WORD_RE.search(seg)
    if m:
        return HINDI_NUMBERS[m.group(1).lower()], "hindi-number-word"
    if re.search(r"\bdozen\b", seg, re.IGNORECASE):
        return 12, "dozen"
    if re.search(r"\bhalf[- ]?dozen\b", seg, re.IGNORECASE):
        return 6, "half-dozen"
    m = BARE_QTY_RE.search(seg)
    if m:
        try:
            return int(float(m.group(1))), "bare-number"
        except ValueError:
            pass
    return None, "none"


def is_meta(segment, customer_name=None):
    """True for headers / delivery / payment / greeting lines."""
    seg = segment.strip()
    if customer_name and customer_name.lower() in seg.lower():
        return True
    return any(rx.search(seg) for rx in META_RES)


def split_lines(text):
    """Split order text into per-item segments (newlines, commas, 'aur'/
    'and'/'और'/'+', numbered list items)."""
    if not text:
        return []
    text = _normalize_digits(text)
    # Collapse spaces/tabs but PRESERVE newlines: OCR markdown and PDFs
    # put each order line on its own line, and a newline is a segment
    # boundary. (Collapsing \s+ here used to merge a whole chit into one
    # segment, which then got skipped as meta because it contained the
    # word "delivery".)
    text = re.sub(r"[ \t]+", " ", text).strip()
    text = re.sub(r"\s+(\d+)[\.\)]\s+", r"\n\1. ", text)
    parts = []
    for chunk in re.split(r"[\n;,+]", text):
        for sub in re.split(r"\s+(?:aur|and|और)\s+", chunk):
            sub = sub.strip(" .")
            if sub:
                parts.append(sub)
    return parts


def find_item_mention(segment, skus):
    """Longest catalog alias appearing in the segment.

    Returns (sku_dict|None, alias_text|None). Longest wins so that
    'maggi 12 wala box' beats plain 'maggi'.
    """
    seg_low = segment.lower()
    best, best_alias = None, None
    for sku in skus:
        for alias in sku["aliases"].split(","):
            alias = alias.strip().lower()
            if alias and alias in seg_low and len(alias) > len(best_alias or ""):
                best, best_alias = sku, alias
    return best, best_alias


def clean_mention(segment):
    """Strip quantities, numbers and filler words from a mention."""
    seg = _normalize_digits(segment)
    seg = UNIT_QTY_RE.sub(" ", seg)
    seg = NUM_WORD_RE.sub(" ", seg)
    seg = BARE_QTY_RE.sub(" ", seg)
    words = [w for w in re.split(r"\s+", seg)
             if w.lower().strip(".,") not in FILLER]
    return re.sub(r"\s+", " ", " ".join(words)).strip(" .")


def parse_order_text(text, skus, customer_name=None):
    """Parse free text into candidate order lines.

    Returns list of dicts: {segment, qty, qty_source, alias_sku, mention,
    skipped: bool}. Meta segments are returned with skipped=True so the
    harness can show what was ignored and why.
    """
    lines = []
    for segment in split_lines(text):
        if is_meta(segment, customer_name):
            lines.append({"segment": segment, "skipped": True,
                          "skip_reason": "meta"})
            continue
        alias_sku, alias_text = find_item_mention(segment, skus)
        rest = segment
        if alias_text:
            rest = re.sub(re.escape(alias_text), " ", segment,
                          flags=re.IGNORECASE)
        qty, qty_source = extract_quantity(rest)
        # NOTE: no fallback to the full segment — a number inside the alias
        # ("12" in "Maggi 12 wala box") is part of the product, not a qty.
        # A missing qty is honest: the line becomes needs_clarification.
        mention = alias_text if alias_text else clean_mention(segment)
        lines.append({
            "segment": segment,
            "qty": qty,
            "qty_source": qty_source,
            "alias_sku": alias_sku["code"] if alias_sku else None,
            "mention": mention or segment,
            "skipped": False,
        })
    return lines
