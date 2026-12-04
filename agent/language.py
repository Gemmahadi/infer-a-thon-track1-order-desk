"""Buyer-language detection: 'hi' (Devanagari), 'hinglish' (romanised Hindi),
or 'en' (English). Used to pick the reply language (PS: reply in the
buyer's language).
"""
import re

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
HINGLISH_MARKERS = {
    "mujhe", "chahiye", "bhejo", "bhej", "do", "dena", "kar", "karo", "wala",
    "wale", "wali", "ka", "ki", "ke", "aur", "bhi", "hai", "hain", "kal",
    "subah", "baje", "kya", "kitna", "kitne", "rupay", "rupaye", "paisa",
    "dabba", "bori", "packet", "namaste", "bhaiya", "sahab", "theek",
    "jaldi", "aaj", "parso", "udhar", "baaki", "hisab", "order", "maal",
}


def detect_language(text):
    """Return 'hi' | 'hinglish' | 'en' for a buyer message."""
    if not text:
        return "en"
    if DEVANAGARI.search(text):
        return "hi"
    words = set(re.findall(r"[a-z]+", text.lower()))
    hits = words & HINGLISH_MARKERS
    if len(hits) >= 2:
        return "hinglish"
    if len(hits) == 1 and len(words) <= 12:
        return "hinglish"
    return "en"
