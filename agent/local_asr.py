"""Voice transcription with an SIE-first, local-fallback policy.

The specified path is SIE whisper (``openai/whisper-large-v3-turbo``).
That model is the SIE catalog's only viable STT model, but on CPU the SIE
adapter forces float32, so it needs ~3.2 GB RSS -- and on this shared 8 GB
VM it gets OOM-killed while the other jobs (K4, Benin, OSC) run (proven
twice, 4 Dec 2026: server SIGKILLed at RSS 3.6 GB, 05:02 UTC, and again
at 05:21 UTC while the model was loading).

So transcription tries SIE first, but only when the VM can actually hold
the model (MemAvailable >= 3.5 GB); otherwise -- or when the SIE call
fails -- it falls back to a LOCAL faster-whisper-small model
(``~/workspace/models/whisper-small``, CTranslate2 int8, CPU, already on
disk). Same Whisper architecture, smaller weights; the fallback is
recorded in the audit trail and in the case record
(``transcribe_source: "local-faster-whisper-small"``) so the demo never
pretends the fallback was SIE. Everything else in the pipeline (OCR,
extraction, embeddings, rerank, guard) is SIE in all cases.

The faster-whisper venv lives at ``~/workspace/tools/faster-whisper-venv``
(it ships its own Python + faster-whisper; the system python does not
have it). The model is loaded once per process and reused.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

FASTER_WHISPER_PY = "/home/hatch/workspace/tools/faster-whisper-venv/bin/python"
LOCAL_MODEL = "/home/hatch/workspace/models/whisper-small"
# whisper-large-v3-turbo needs ~3.2 GB fp32 + server base; require headroom.
SIE_MIN_MEM_AVAILABLE_MB = 3500

_model = None


def _mem_available_mb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except Exception:  # noqa: BLE001 - unknown RAM means "do not risk SIE"
        return 0
    return 0


def _load_local_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(LOCAL_MODEL, device="cpu",
                              compute_type="int8")
    return _model


def transcribe_local(audio_path, language="hi"):
    """Transcribe with the local faster-whisper-small model.

    Returns {'text', 'language', 'seconds', 'source': 'local-...'}.
    Runs in-process when this interpreter has faster-whisper, otherwise
    as a subprocess under the faster-whisper venv (the pipeline runs
    under sie-venv, which does NOT have faster-whisper installed).
    """
    t0 = time.time()
    try:
        model = _load_local_model()
    except ModuleNotFoundError:
        return transcribe_local_subprocess(audio_path, language=language)
    segments, info = model.transcribe(audio_path, language=language)
    text = " ".join(s.text.strip() for s in segments).strip()
    return {"text": text,
            "language": getattr(info, "language", None) or language,
            "seconds": round(time.time() - t0, 1),
            "source": "local-faster-whisper-small"}


def transcribe_voice(sie, audio_path, language="hi",
                     sie_provision_timeout_s=240):
    """Transcribe a voice note: SIE first when RAM allows, else local.

    Returns (result_dict, meta_dict). ``meta`` always carries
    ``transcribe_source`` so the caller can record which engine ran.
    """
    avail = _mem_available_mb()
    if sie is not None and avail >= SIE_MIN_MEM_AVAILABLE_MB:
        try:
            if sie.healthy():
                res = sie.transcribe(
                    audio_path, language=language,
                    provision_timeout_s=sie_provision_timeout_s)
                res["source"] = "sie-whisper-large-v3-turbo"
                meta = {"transcribe_source": "sie-whisper-large-v3-turbo",
                        "transcribe_seconds": res["seconds"]}
                return res, meta
        except Exception as exc:  # noqa: BLE001 - any SIE failure -> fallback
            reason = f"sie failed ({type(exc).__name__}: {exc})"
            return _fallback(audio_path, language, reason)
        return _fallback(audio_path, language,
                         "sie server not healthy (readyz failed)")
    reason = (f"MemAvailable {avail} MB < {SIE_MIN_MEM_AVAILABLE_MB} MB "
              "needed for SIE whisper fp32")
    return _fallback(audio_path, language, reason)


def _fallback(audio_path, language, reason):
    res = transcribe_local(audio_path, language=language)
    meta = {"transcribe_source": "local-faster-whisper-small",
            "transcribe_fallback_reason": reason,
            "transcribe_seconds": res["seconds"]}
    return res, meta


def transcribe_local_subprocess(audio_path, language="hi"):
    """Transcribe via the faster-whisper venv as a subprocess.

    Used when the caller's Python cannot import faster-whisper (the model
    lives in its own venv). Prints the transcript JSON to stdout.
    """
    code = (
        "import json,sys,time; "
        "from faster_whisper import WhisperModel; "
        f"m=WhisperModel({LOCAL_MODEL!r},device='cpu',compute_type='int8'); "
        f"segs,info=m.transcribe({audio_path!r},language={language!r}); "
        "print(json.dumps({'text':' '.join(s.text.strip() for s in segs).strip(),"
        "'language':getattr(info,'language',None) or " + repr(language) + "}))"
    )
    t0 = time.time()
    proc = subprocess.run([FASTER_WHISPER_PY, "-c", code],
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"local ASR failed: {proc.stderr.strip()[-300:]}")
    import json
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    out["seconds"] = round(time.time() - t0, 1)
    out["source"] = "local-faster-whisper-small"
    return out
