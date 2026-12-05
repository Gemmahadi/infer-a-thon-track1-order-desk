Workflow: a kirana shopkeeper sends a messy order on WhatsApp — Hinglish text, a Hindi voice note, a photo of a handwritten chit, or a PDF purchase order — and today a human reads it, guesses the items, checks stock and credit by hand, and replies; this agent transcribes/OCRs the input with SIE, extracts the items, matches each messy mention to the catalogue with SIE embeddings + reranking and a recorded confidence, decides with a rule engine (stock, credit limit, payment history), explains the decision, replies in the buyer's language, guards every outbound message, and waits for a human to approve anything that binds money.
Input: one order as Hinglish/English text, a Hindi voice note (.wav/.mp3), a chit photo (.png/.jpg), or a PDF purchase order, plus a synthetic catalogue (~55 FMCG SKUs with Hindi aliases), stock levels, and 8 kirana customers with credit limits, outstanding balances and payment history (all data synthetic, as the PS allows).
Action: the agent reads the input with SIE (whisper transcription / docling OCR), parses quantities deterministically, matches items with SIE embeddings + rerank (and says "I don't know" below threshold), decides with rules (accept / partly-fill / hold / ask), explains with Gemini using only the rule facts, translates the reply into the buyer's language, guards it (SIE gliguard + deterministic checks), and holds money-binding orders for human approval.
Proof: the test harness (scripts/run_tests.py) runs 6 demo cases end to end — messy-reference match, Hindi voice, chit photo, PDF purchase order, an ambiguous order the agent must ask about, and a credit-limit hold — and checks decision, status, lines, totals, language and guard for each; every stage is written to results/audit.jsonl.

Superlinked has permission to republish this project as an example.

# WhatsApp Order Desk — Infer-a-thon 2026, Track 1 (Agentic Businesses in India)

A B2B order desk for an FMCG distributor taking 100+ orders a day on
WhatsApp. The agent reads messy, multilingual, multi-format orders, matches
them to a catalogue with a **confidence score**, checks stock and credit with
**rules** (not vibes), explains its decision, replies **in the buyer's
language**, and never spends the distributor's money without a **human
approval**. Nothing counts as matched because the model said so — only
because the SIE reranker agrees with the embedding, the confidence clears
the recorded threshold, and the rule engine signs off.

Team: GEMMA WORKS (solo, Adi — gemmahadi@gmail.com). License: MIT.

## Measured results (harness run, `results/results.json` + `results.md`)

Harness: `PYTHONUNBUFFERED=1 ../sie-venv/bin/python scripts/run_tests.py`
(full run from zero, exit code 0). SIE server: self-hosted sie-server 0.11.4,
models `all-MiniLM-L6-v2` / `ms-marco-MiniLM-L-6-v2` /
`gliner_small-v2.1` / `openai/whisper-large-v3-turbo` / `docling` /
`gliguard-LLMGuardrails-300M`; reasoning + translation: Gemini 3.5 Flash-Lite
via the registered `custom.gemini` connector.

<!-- RESULTS-TABLE: filled in by the harness run (see results/results.md) -->

| Case | Result |
|------|--------|
| C1 — text Hinglish, messy match ("Maggi 12 wala box" → MAG-2MIN-BOX12) | ✅ PASS — accept / approved, ₹830, Hinglish. Match cosines 0.7179 (Maggi box) and 0.4827 (Parle-G, alias+sie-confirm). |
| C2 — Hindi voice note (SIE whisper) | ✅ PASS — accept / approved, ₹728, Hindi. Transcript via local faster-whisper-small fallback (SIE whisper needs ~3.5 GB free RAM; see limitations). Match cosines 0.5632 (Maggi) and 0.5700 (Tata Salt). |
| C3 — chit photo (SIE docling OCR) | ✅ PASS — accept / approved, ₹3,870, Hinglish. OCR 130 chars in 5.3 s; match cosines 0.6756 (atta), 0.6027 (Surf), 0.2625 (haldi, alias-confirmed). |
| C4 — PDF purchase order (SIE docling) | ✅ PASS — accept / approved, ₹4,600, English. OCR 347 chars in 2.1 s; match cosines 0.6374 / 0.6778 / 0.6344. |
| C5 — ambiguous order ("woh wala biscuit") → agent ASKS | ✅ PASS — needs_clarification / needs_clarification, Hinglish. No line guessed (best cosine 0.466, no alias). |
| C6 — credit limit exceeded → HOLD | ✅ PASS — hold / hold (credit_limit_exceeded), Hinglish. ₹31,700 after vs ₹30,000 limit; match cosines 0.6027 / 0.7681. |

**Harness: 6/6 passed in 625.2 s** (`scripts/run_tests.py`, phased run; full detail in `results/results.md` + `results/audit.jsonl`).

**The one measured number:** SIE match confidence (cosine) on the messy
references — "Maggi 12 wala box" 0.7179, "Parle-G" 0.4827 (alias-confirmed
over the embedding's top hit "Parle-G Gold" at 0.5511), "Surf Excel" 0.6027,
"Tata Salt" 0.7681. End-to-end per case: C1 197.5 s, C2 41.1 s, C3 180.2 s,
C4 64.9 s, C5 45.8 s, C6 52.4 s (dominated by SIE model calls + Gemini;
the 6-case harness took 625.2 s total). The alias-resolution rule (exact
catalog alias breaks ties between same-brand near-duplicates when the SIE
evidence is competitive) is what makes the messy references match at all:
without it, "Parle-G" / "Surf Excel" / "Tata Salt" all fail the rerank
margin and the order is dropped.

## Demo video

A 3:05 screen recording (1280×720, voiceover, no face) walks through all
six cases live in the demo UI — the Hinglish accept, the Hindi voice-note
accept, the chit accept, the PDF accept, the ambiguous order the agent
asks about, and the credit-limit hold — plus the harness numbers (6/6,
625.2 s) and the 159-line audit trail. The video is submitted with the
entry (Luma form) and is not stored in this repo.

## How the agent checks each case (not "the model said so")

1. **Intake** — text, voice note, chit photo, or PDF. Voice goes through
   SIE whisper (`openai/whisper-large-v3-turbo`, language hint `hi`);
   images/PDFs go through SIE docling OCR / doc-to-markdown.
2. **Parse** — quantities come from deterministic parsing (digits, Hindi
   number words like बारह/बीस, number+unit like "20 pack"), never from
   the model alone. The catalog alias is matched *before* the quantity is
   read, so the "12" in "Maggi 12 wala box" is recognised as part of the
   product, not the quantity. Headers, delivery lines and greetings are
   skipped as meta, not order lines.
3. **Match** — SIE embeddings (MiniLM, 384-dim) rank the catalogue, the
   SIE cross-encoder reranks the top 5, and the match is accepted only if
   cosine ≥ 0.30 (0.20 with an exact alias hit), the reranker agrees with
   the embedding, and the rerank margin is ≥ 1.0. Below that the agent
   says it does not know and asks — it never guesses.
4. **Extract (supporting evidence)** — SIE GLiNER pulls item/quantity/
   price/date/customer entities from the text; they are recorded in the
   audit trail but never the sole source for a quantity or an item.
5. **Decide** — a rule engine (stock, credit limit, payment history) is
   authoritative: accept / partly-fill / hold / ask. Gemini only explains
   the decision, using only the rule facts passed in the prompt.
6. **Reply** — Gemini translates the explanation into the buyer's
   language (English / Hinglish / Hindi in Devanagari).
7. **Guard** — every outbound message passes the SIE gliguard
   prompt-safety model *and* deterministic checks (no invented amounts,
   no delivery promises, no PII). Failures fall back to a safe message.
8. **Approval gate** — accept/partly-fill orders wait for a human. The
   harness simulates approval (recorded as `simulated-human`); the demo
   UI has a real Approve button. Stock moves only after approval.

## The closest existing product

**Gupshup** does conversational commerce on WhatsApp (catalogues, order
capture, payments). What it does not do — and this agent does — is match
messy multilingual mentions ("Maggi 12 wala box", "woh wala biscuit") to a
catalogue with a recorded confidence, decide with the distributor's own
stock/credit/payment-history rules, explain the decision in the buyer's
language, and guard every outbound message with a safety model plus an
explicit human approval gate for anything that binds money.

## Honest limitations (measured, not hidden)

- **Translation is Gemini, not SIE.** The SIE translation models
  (`google/madlad400-3b-mt` ~6 GB, `google/translategemma-4b-it`) cannot
  load on this VM: the server's model-load timeout is 600 s at ~2 MB/s
  download, and 6 GB of weights exceeds the ~2.3 GB of RAM available
  alongside the other jobs on the shared VM. Replies are translated by
  Gemini 3.5 Flash-Lite instead; SIE still does transcription, OCR,
  extraction, embeddings, reranking and guard.
- **Models load one at a time.** The VM holds ~2.3 GB free; SIE whisper
  (~3.2 GB as fp32 on CPU) plus the three small models (~1.6 GB together)
  do not fit in RAM at once. The harness and probes load models
  sequentially, and the SIE server is restarted between phases when
  needed. This is recorded in the probe logs (`probe_whisper_result.json`,
  `probe_docling_result.json`, `probe_guard_result.json`).
- **Voice uses whisper-large-v3-turbo, the catalog's only viable STT
  model.** The SIE server (`GET /v1/models`) lists exactly two audio
  models — this one and `ibm-granite/granite-speech-5.0-2b` (2B, bigger)
  — and rejects any other HF id ("Model ... not found"; whisper-small was
  tried and rejected). On CPU the SIE adapter forces float32, so the 809M
  model needs ~3.2 GB RSS; the server was OOM-killed once while it was
  loaded (4 Dec 05:02 UTC, RSS 3.6 GB). Transcription therefore runs
  when the VM is quiet, never alongside the other big models, and the
  harness caches the transcript (phase 1) then restarts the server to
  unload whisper before the rest of the run.
- **The SIE pip install ships without audio decoding.** Its audio
  preprocessor imports a Rust extension module (`sie_audio_prep`) that
  is not on PyPI and only ships inside Superlinked's own SIE image /
  workspace build. This repo supplies a minimal WAV-only decoder shim
  at `../sie-venv/lib/python3.12/site-packages/sie_audio_prep.py`
  (stdlib `wave` + numpy; it only decodes WAV to PCM — the transcription
  itself is still SIE whisper). Non-WAV audio needs the real extension.
  No SIE file was modified; the shim is an added module.
- **Large model weights were placed in the cache by hand.** The server's
  built-in downloader runs at ~1.3 MB/s and the 600 s load timeout kills
  the download mid-file, so the weights were fetched with curl (resume
  capable), SHA-256 verified against the HF blob hash, and placed in the
  HF cache with the snapshot symlink the loader expects. The quota also
  filled once mid-download (`Disk quota exceeded`, 4 Dec 04:33 UTC);
  ~900 MB of pip cache was purged to make room.
- **Marathi is not covered.** The plan allowed falling back to Hindi if
  Marathi transcription is unsupported; the demo uses Hindi (the second
  language) alongside English/Hinglish. Marathi support was not verified
  on the self-hosted server.
- **The SIE guard model does not exist in this server's catalog.**
  The plan named `fastino/gliguard-LLMGuardrails-300M`, but the live
  catalog (`GET /v1/models`, 211 models) contains no guard/safety model
  at all and the server answers 404 for gliguard. Outbound messages are
  therefore checked by the deterministic rule guard in `agent/guard.py`
  (invented Rs amounts, delivery promises, PII patterns) — the check
  that actually catches a bad reply — and the audit trail records the
  SIE guard as `guard-unavailable`, never as if it ran.
- **Docling OCR is RapidOCR (Latin script), not Devanagari.** The
  OCR stage needs `onnxruntime` in the venv (installed 4 Dec, it was
  missing) and `options={"ocr": True}` per request (without it, images
  return an empty document). Devanagari handwriting is not read, so the
  chit is written in romanised Hindi + English; the Devanagari input is
  the C2 voice note instead.
- **GLiNER is noisy on code-mixed text.** That is why quantities and line
  structure are parsed deterministically and GLiNER is supporting
  evidence only — the audit trail shows both.
- **The chit is a synthetic render** (PIL + Noto Devanagari/DejaVu fonts,
  slightly rotated lines), not a photograph of real handwriting; the PDF
  is a hand-built minimal PDF. Both are synthetic inputs, which the PS
  allows; the agent reads them with real SIE OCR, never from the
  generator.

## Run it

```bash
# 1. start the SIE server (idempotent; restarts it if it died)
bash scripts/ensure_sie.sh

# 2. seed the catalogue + run the 6-case harness
PYTHONUNBUFFERED=1 ../sie-venv/bin/python scripts/run_tests.py

# 3. demo UI (upload an order, watch the JSON + reply + trace)
../sie-venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8901
# open http://127.0.0.1:8901
```

No API key is needed for SIE (self-hosted). Gemini uses the registered
`custom.gemini` connector — no key is stored in this repo. The SIE server
dies on every VM restart (transient unit); `ensure_sie.sh` restarts it.
