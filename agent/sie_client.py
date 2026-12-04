"""SIE client wrapper for Track 1 (self-hosted Superlinked Inference Engine).

Same proven pattern as Track 2 (../track2/sie_client.py): proxy env vars
unset on import, plain model ids only, small model variants only.

Models (cached in ../hf-cache unless noted):
- encode:   sentence-transformers/all-MiniLM-L6-v2 (384-dim) [cached, proven]
- rerank:   cross-encoder/ms-marco-MiniLM-L-6-v2 [cached, proven]
- extract:  urchade/gliner_small-v2.1 [cached, proven]
- transcribe: openai/whisper-large-v3-turbo (809M; the SIE catalog's only
  usable STT model -- see TRANSCRIBE_MODEL note below)
- ocr:      docling (superlinked/docling-artifacts, image + PDF -> markdown)
- guard:    fastino/gliguard-LLMGuardrails-300M (prompt_safety: safe/unsafe)

No API key is needed (self-host) and none is read from anywhere.

Translation is deliberately NOT done with SIE here: the SIE translation
models (google/madlad400-3b-mt ~6 GB, google/translategemma-4b-it) cannot
load on this VM (server load timeout 600 s at ~2 MB/s, and 6 GB of RAM
against ~2.3 GB available). Replies are translated by Gemini instead —
see agent/llm.py. This is recorded in the README as an honest limitation.
"""
import os

# MUST happen before sie_sdk / httpx read the environment.
# The sandbox proxy breaks localhost httpx calls (InvalidURL from the IPv6
# bracket in no_proxy), so the vars are popped here — but they are STASHED
# first: agent/llm.py restores them for the Gemini subprocess, which DOES
# need the proxy to reach generativelanguage.googleapis.com.
SAVED_PROXY_ENV = {}
for _v in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
           "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY"):
    if _v in os.environ:
        SAVED_PROXY_ENV[_v] = os.environ.pop(_v)

import time

import numpy as np

ENCODE_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
EXTRACT_MODEL = "urchade/gliner_small-v2.1"
# Model note (4 Dec 2026): the SIE server catalog (GET /v1/models) lists
# exactly two audio models -- openai/whisper-large-v3-turbo and
# ibm-granite/granite-speech-5.0-2b (2B, bigger). Arbitrary HF ids are
# rejected ("Model ... not found"). whisper-small was tried and rejected
# by the catalog, so large-v3-turbo is the only viable STT model here.
# On CPU the SIE adapter forces float32, so the 809M model needs ~3.2 GB
# RSS; the server was OOM-killed once while it was loaded (4 Dec 05:02
# UTC, RSS 3.6 GB) -- run transcription when the VM is quiet, and never
# alongside the other big models. The weights are cached in ../hf-cache
# (SHA-256 verified, placed by hand because the server's downloader is
# too slow for the 600 s load timeout).
TRANSCRIBE_MODEL = "openai/whisper-large-v3-turbo"
OCR_MODEL = "docling"
GUARD_MODEL = "fastino/gliguard-LLMGuardrails-300M"

SIE_BASE_URL = os.environ.get("SIE_BASE_URL", "http://localhost:8080")


class SIEUnavailable(RuntimeError):
    """Raised when the SIE server cannot be reached after retries."""


class SIEClient:
    def __init__(self, base_url=SIE_BASE_URL, timeout=300.0, retries=3):
        self.base_url = base_url
        self.timeout = timeout
        self.retries = retries
        self._client = None
        self._encode_cache = {}

    def _get_client(self):
        if self._client is None:
            from sie_sdk import SIEClient as _SDKClient
            self._client = _SDKClient(self.base_url)
        return self._client

    def healthy(self, timeout=5.0):
        """True if the server answers /readyz with 'ok' (proxy-free urllib)."""
        import urllib.request
        try:
            with urllib.request.urlopen(
                    self.base_url.rstrip("/") + "/readyz", timeout=timeout) as r:
                return r.read().decode().strip().lower().startswith("ok")
        except Exception:
            return False

    def _call(self, label, fn, retries=None, sleep_base=10):
        last = None
        for attempt in range(1, (retries or self.retries) + 1):
            try:
                t0 = time.time()
                out = fn(self._get_client())
                return out, time.time() - t0
            except Exception as exc:  # noqa: BLE001 - retry then surface
                last = exc
                time.sleep(sleep_base * attempt)
        raise SIEUnavailable(
            f"SIE {label} failed after {retries or self.retries} attempts: {last}")

    def encode(self, text):
        """Return the 384-dim dense embedding for one text (cached)."""
        if text in self._encode_cache:
            return self._encode_cache[text]
        from sie_sdk.types import Item
        out, _dt = self._call(
            "encode",
            lambda c: c.encode(ENCODE_MODEL, Item(text=text)))
        vec = np.array(out["dense"], dtype=np.float64)
        self._encode_cache[text] = vec
        return vec

    def encode_many(self, texts):
        return [self.encode(t) for t in texts]

    def rerank(self, query, docs):
        """Score docs against query. Returns list of {'item_id','score','rank'}."""
        from sie_sdk.types import Item
        out, _dt = self._call(
            "score",
            lambda c: c.score(RERANK_MODEL, Item(text=query),
                              [Item(text=d) for d in docs]))
        return out["scores"]

    def extract(self, text, labels):
        """GLiNER structured extraction. Returns list of entity dicts."""
        from sie_sdk.types import Item
        out, _dt = self._call(
            "extract",
            lambda c: c.extract(EXTRACT_MODEL, Item(text=text), labels=labels))
        return out.get("entities", [])

    def transcribe(self, audio_path, language=None, retries=5,
                   provision_timeout_s=900):
        """Whisper transcription. Returns {'text', 'language', 'seconds'}.

        The model downloads (~1.6 GB) on first use and can hit the server's
        600 s load timeout; HF Hub downloads resume, so retry (default 5).
        `language` is a hint ('hi', 'en', ...); None = auto-detect.
        `provision_timeout_s` is the SDK's per-attempt wait for the model
        to become ready -- callers that fall back to local ASR pass a
        short value (240) so a stuck load does not burn the whole run.
        """
        out, dt = self._call(
            "transcribe",
            lambda c: c.extract(
                TRANSCRIBE_MODEL, {"audio": audio_path},
                options={"language": language} if language else None,
                provision_timeout_s=provision_timeout_s),
            retries=retries, sleep_base=15)
        text = ""
        lang = language
        if isinstance(out, dict):
            # whisper adapter returns entities with the transcript text
            ents = out.get("entities", []) or []
            for e in ents:
                if isinstance(e, dict) and e.get("text"):
                    text = e["text"]
            text = text or out.get("text", "") or ""
            lang = out.get("language") or lang
            if not text and out.get("transcript"):
                text = out["transcript"]
        return {"text": text, "language": lang, "seconds": round(dt, 1),
                "raw": out}

    def ocr(self, path, retries=3):
        """Docling OCR / doc-to-markdown for an image or PDF.

        Returns {'markdown', 'seconds'}. The docling adapter returns the
        parsed document; markdown text is pulled from its payload.
        """
        out, dt = self._call(
            "ocr",
            # options={"ocr": True} is REQUIRED for images: without it
            # docling only reads an embedded text layer (a PDF has one,
            # a PNG chit does not) and returns an empty document.
            lambda c: c.extract(OCR_MODEL, {"document": path},
                                options={"ocr": True}),
            retries=retries, sleep_base=15)
        md = _docling_markdown(out)
        return {"markdown": md, "seconds": round(dt, 1), "raw": out}

    def guard(self, text, retries=2):
        """Prompt-safety guard on one outbound message.

        NOTE (4 Dec 2026): the planned model
        fastino/gliguard-LLMGuardrails-300M is NOT in this server's live
        catalog (GET /v1/models, 211 models, no guard/safety model at
        all) -- the server answers 404 for it, so this always returns
        guard-unavailable. The caller (agent/guard.py) then applies the
        deterministic rule-based guard (invented amounts, delivery
        promises, PII patterns), which is authoritative and is what
        actually protects outbound messages. The rule guard is tested
        in the pure-function tests; the SIE guard is recorded as
        unavailable in the audit trail, never pretended to have run.
        Returns {'safe': bool, 'score': float, 'label': str}.
        """
        try:
            out, _dt = self._call(
                "guard",
                lambda c: c.extract(GUARD_MODEL, {"text": text},
                                    labels=["safe", "unsafe"]),
                retries=retries, sleep_base=10)
        except SIEUnavailable:
            return {"safe": True, "score": 0.0, "label": "guard-unavailable"}
        ents = out.get("entities", []) if isinstance(out, dict) else []
        label = ""
        score = 0.0
        for e in ents:
            if isinstance(e, dict):
                label = e.get("label", "") or e.get("text", "")
                score = float(e.get("score", 0.0) or 0.0)
        if not label and isinstance(out, dict):
            label = str(out.get("label", "") or out.get("text", ""))
        safe = label.lower() != "unsafe"
        return {"safe": safe, "score": score, "label": label or "safe"}


def _docling_markdown(out):
    """Best-effort extraction of markdown text from a docling result.

    Real SIE response shape (verified 4 Dec 2026 against the docling
    adapter): top-level keys are entities/relations/.../data/model/request,
    and the document lives in ``out["data"]`` with ``text`` and
    ``markdown`` keys. Older guesses (``document``, top-level ``texts``)
    are kept as fallbacks.
    """
    if isinstance(out, str):
        return out
    if not isinstance(out, dict):
        return ""
    for key in ("markdown", "text", "content"):
        v = out.get(key)
        if isinstance(v, str) and v.strip():
            return v
    for container_key in ("data", "document"):
        doc = out.get(container_key)
        if isinstance(doc, dict):
            for key in ("markdown", "text"):
                v = doc.get(key)
                if isinstance(v, str) and v.strip():
                    return v
            texts = doc.get("texts") or []
            parts = []
            for t in texts:
                if isinstance(t, dict) and t.get("text"):
                    parts.append(t["text"])
            if parts:
                return "\n".join(parts)
    texts = out.get("texts") or []
    parts = []
    for t in texts:
        if isinstance(t, dict) and t.get("text"):
            parts.append(t["text"])
    if parts:
        return "\n".join(parts)
    ents = out.get("entities", []) or []
    parts = [e.get("text", "") for e in ents
             if isinstance(e, dict) and e.get("text")]
    return "\n".join(parts)


def cosine(a, b):
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return float(a @ b / (na * nb))
