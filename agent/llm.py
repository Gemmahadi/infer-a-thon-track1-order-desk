"""Gemini reasoning + translation via the registered custom.gemini connector.

The credential NEVER appears here: gemini.py obtains an hsurr: surrogate
from dynamic_credentials and the egress layer swaps in the real key.
Calls go through `POST /v1beta/interactions` (see the connector doc:
the --system flag is broken, so instructions are prepended to the input).

Used for: decision explanations (grounded ONLY in the rule-engine facts
passed in the prompt — never allowed to invent numbers) and translating
replies into the buyer's language. Gemini never overrides the rule engine.
"""
import json
import os
import subprocess

GEMINI_PY = os.path.expanduser(
    "~/workspace/custom-connectors/custom.gemini/bin/gemini.py")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


class GeminiUnavailable(RuntimeError):
    pass


def _subprocess_env():
    """Env for the gemini.py subprocess.

    The process may have imported agent/sie_client, which pops the proxy
    vars (localhost httpx breaks with them). Gemini NEEDS the proxy to
    reach generativelanguage.googleapis.com, so restore the stashed values.
    """
    env = dict(os.environ)
    try:
        from sie_client import SAVED_PROXY_ENV
        env.update(SAVED_PROXY_ENV)
    except Exception:  # noqa: BLE001 - no stash means nothing to restore
        pass
    return env


def generate(prompt, model=MODEL, timeout=120):
    """One text reply from Gemini. Returns the reply string."""
    cmd = ["python3", GEMINI_PY, "generate", prompt, "-m", model]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, env=_subprocess_env())
    except subprocess.TimeoutExpired as exc:
        raise GeminiUnavailable(f"Gemini call timed out: {exc}")
    if proc.returncode != 0:
        raise GeminiUnavailable(
            f"Gemini call failed (rc={proc.returncode}): "
            f"{proc.stderr.strip()[:300]}")
    out = proc.stdout.strip()
    if not out:
        raise GeminiUnavailable("Gemini returned an empty reply")
    return out


def explain_decision(facts, buyer_language):
    """Explain a rule-engine decision in 1-2 sentences, buyer's language.

    `facts` is a dict with the decision, totals, stock/credit numbers.
    The model must use ONLY these numbers.
    """
    prompt = (
        "You are the distributor's order desk. Explain this order decision "
        "to the shopkeeper in 1-2 short sentences, in this language: "
        f"{buyer_language}. Use ONLY the facts below. Do not invent any "
        "number, price, date, or item. Do not add offers or promises.\n\n"
        f"FACTS (JSON):\n{json.dumps(facts, ensure_ascii=False)}\n\n"
        "Reply with the explanation only, no preamble."
    )
    return generate(prompt)


def translate_reply(english_text, buyer_language):
    """Translate a short reply into the buyer's language (hi / hinglish / en).

    'hinglish' = Hindi in Latin script (how Indian shopkeepers type on
    WhatsApp). 'hi' = Hindi in Devanagari script.
    """
    if buyer_language in ("en", "english"):
        return english_text
    target = ("Hindi in Devanagari script" if buyer_language == "hi"
              else "Hinglish (Hindi words in Latin script, as typed on "
                   "WhatsApp in India)")
    prompt = (
        "Translate the following short shopkeeper reply into "
        f"{target}. Keep numbers, product names, amounts in rupees (Rs), "
        "and dates EXACTLY as they are. Keep it short and polite, as a "
        "WhatsApp message from a distributor. Reply with the translation "
        "only, no preamble.\n\n"
        f"TEXT:\n{english_text}"
    )
    return generate(prompt)
