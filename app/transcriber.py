from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx

from .config import FFMPEG_BIN, SUPPORTED_LANGUAGES

# ---------------------------------------------------------------------------
# Universal Unicode normalization & helpers
# ---------------------------------------------------------------------------

_WORD_NORM_RE = re.compile(r"[^\w\u0900-\u0DFF\u3040-\u9FFF\uAC00-\uD7AF\u0600-\u06FF]")
_PURE_PUNCT_RE = re.compile(r"^[\.,!?;:…—–\-]+$")

_DEFAULT_GEMINI_MODELS = (
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.7-flash",
    "gemini-flash-latest",
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
)

# ---------------------------------------------------------------------------
# Spoken Tamil -> natural Tanglish dictionary + phonetic fallback
# ---------------------------------------------------------------------------

_SPOKEN_TAMIL_MAP = {
    "ப்ரோ": "bro", "புரோ": "bro", "பிரோ": "bro", "பரோ": "bro",
    "லைவ்": "live", "லைவில்": "live-la", "லைவில": "live-la", "லைவ்ல": "live-la",
    "கேம்": "game", "கேமில்": "game-la", "கேம்ல": "game-la",
    "வீடியோ": "video", "சேனல்": "channel", "சப்ஸ்கிரைப்": "subscribe",
    "லைக்": "like", "ஷேர்": "share", "கமெண்ட்": "comment",
    "சூப்பர்": "super", "செம": "sema", "செம்ம": "semma", "ஓகே": "ok",
    "வணக்கம்": "vanakkam", "நண்பா": "nanbaa", "நண்பர்களே": "nanbargale",
    "அண்ணா": "anna", "தம்பி": "thambi", "மச்சான்": "machaan", "மச்சி": "machi",
    "பாரு": "paaru", "பாருங்க": "paarunga", "பாக்கலாம்": "paakalam",
    "எப்படி": "epdi", "எப்ப": "eppa", "எங்க": "enga", "என்ன": "enna", "ஏன்": "yen",
    "இருக்கு": "irukku", "இருக்கேன்": "irukken", "இருக்கோம்": "irukkom",
    "இருக்கீங்க": "irukkeenga", "இல்ல": "illa", "இல்லை": "illa",
    "பண்ணு": "pannu", "பண்ணலாம்": "pannalam", "பண்றேன்": "panren",
    "வாங்க": "vaanga", "வா": "vaa", "போ": "po", "போலாம்": "polaam", "போகலாம்": "pogalam",
    "சொல்லு": "sollu", "சொல்லுங்க": "sollunga", "தெரியும்": "theriyum", "தெரியாது": "theriyaadhu",
    "ஆமா": "aama", "ஆமாம்": "aamaam", "அப்பறம்": "appuram", "அப்புறம்": "appuram",
    "இப்போ": "ippo", "இப்ப": "ippa", "ரொம்ப": "romba", "நல்லா": "nallaa",
    "இது": "idhu", "அது": "adhu", "இவன்": "ivan", "அவன்": "avan", "நம்ம": "namma",
    "எனக்கு": "enaku", "உனக்கு": "unaku", "நான்": "naan", "நீ": "nee", "நீங்க": "neenga",
    "நாங்க": "naanga", "வாடா": "vaada", "போடா": "poda", "டா": "da", "டேய்": "dei",
    "அய்யோ": "aiyyo", "ஆனா": "aana", "கூட": "kooda", "தான்": "dhaan",
    "வந்தாச்சு": "vandhaachu", "முடிஞ்சது": "mudinjadhu", "சரி": "sari", "வேற": "vera",
    "மட்டும்": "mattum", "எல்லாம்": "ellam", "ஒரு": "oru", "ரெண்டு": "rendu", "மூணு": "moonu",
    "பாய்": "bye", "ஹலோ": "hello", "ஹாய்": "hi", "வேண்டாம்": "vendaam", "வேணாம்": "venaam",
    "வேணும்": "venum", "வேண்டும்": "venum", "கிடைக்கும்": "kidaikkum", "கண்டிப்பா": "kandippaa",
    "வரேன்": "varen", "வர்றேன்": "varren", "வந்துட்டேன்": "vandhutten", "போயிட்டேன்": "poitten",
    "கொஞ்சம்": "konjam", "நிறைய": "neraiya", "அடி": "adi", "அடிடா": "adida", "கில்": "kill",
    "ரஷ்": "rush", "டீம்மேட்": "teammate", "ரெவைவ்": "revive", "லூட்": "loot", "ஜோன்": "zone",
}

_TAMIL_VOWELS = {
    "அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo",
    "எ": "e", "ஏ": "e", "ஐ": "ai", "ஒ": "o", "ஓ": "o", "ஔ": "au", "ஃ": "h",
}
_TAMIL_VOWEL_SIGNS = {
    "ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo",
    "ெ": "e", "ே": "e", "ை": "ai", "ொ": "o", "ோ": "o", "ௌ": "au",
}
_TAMIL_CONSONANTS = {
    "க": "k", "ங": "ng", "ச": "ch", "ஞ": "nj", "ட": "t", "ண": "n",
    "த": "th", "ந": "n", "ப": "p", "ம": "m", "ய": "y", "ர": "r",
    "ல": "l", "வ": "v", "ழ": "zh", "ள": "l", "ற": "r", "ன": "n",
    "ஜ": "j", "ஷ": "sh", "ஸ": "s", "ஹ": "h", "க்ஷ": "ksh",
}
_TAMIL_PULLI = "்"

_DEV_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऋ": "ri",
}
_DEV_SIGNS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ं": "n", "ँ": "n", "ः": "h",
}
_DEV_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h", "ड़": "r", "ढ़": "rh",
}

_HALLUCINATION_PHRASES = {
    "thank you for watching",
    "thanks for watching",
    "please subscribe",
    "subscribe to my channel",
    "like and subscribe",
    "subtitles by",
    "amara.org",
}


def _word_norm(txt: str) -> str:
    return _WORD_NORM_RE.sub("", (txt or "").lower())


def transliterate_tamil(text: str) -> str:
    """Convert Tamil Unicode text into natural spoken Tanglish."""
    m = re.match(r"^([^\u0B80-\u0BFF]*)([\u0B80-\u0BFF]+)([^\u0B80-\u0BFF]*)$", text.strip())
    if m and m.group(2) in _SPOKEN_TAMIL_MAP:
        return f"{m.group(1)}{_SPOKEN_TAMIL_MAP[m.group(2)]}{m.group(3)}"

    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _TAMIL_CONSONANTS:
            cons = _TAMIL_CONSONANTS[ch]
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == _TAMIL_PULLI:
                out.append(cons)
                i += 2
            elif nxt in _TAMIL_VOWEL_SIGNS:
                out.append(cons + _TAMIL_VOWEL_SIGNS[nxt])
                i += 2
            else:
                out.append(cons + "a")
                i += 1
        elif ch in _TAMIL_VOWELS:
            out.append(_TAMIL_VOWELS[ch])
            i += 1
        else:
            out.append(ch)
            i += 1
    res = "".join(out)
    res = re.sub(r"nth", "ndh", res)
    res = re.sub(r"np", "nb", res)
    res = re.sub(r"mp", "mb", res)
    res = re.sub(r"kku$", "ku", res)
    res = re.sub(r"^ch([aeiou])", r"s\1", res)
    res = re.sub(r"piroo?", "bro", res)
    return res


def transliterate_devanagari(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _DEV_CONSONANTS:
            cons = _DEV_CONSONANTS[ch]
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == "्":
                out.append(cons)
                i += 2
            elif nxt in _DEV_SIGNS:
                out.append(cons + _DEV_SIGNS[nxt])
                i += 2
            else:
                is_end = (i + 1 == n) or (not ("\u0900" <= nxt <= "\u097F"))
                out.append(cons if is_end else cons + "a")
                i += 1
        elif ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
            i += 1
        elif ch in _DEV_SIGNS:
            out.append(_DEV_SIGNS[ch])
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def romanize_word(word: str, lang_id: str) -> str:
    if any("\u0B80" <= c <= "\u0BFF" for c in word):
        return transliterate_tamil(word)
    if any("\u0900" <= c <= "\u097F" for c in word):
        return transliterate_devanagari(word)
    return word


def available_engines() -> dict[str, bool]:
    has_fw = False
    try:
        import importlib.util
        has_fw = importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        has_fw = False
    return {
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
        "claude": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "groq": bool(os.environ.get("GROQ_API_KEY")),
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "local": has_fw,
    }


_HTTP_CLIENT = httpx.Client(timeout=50.0)


def _extract_wav_16k(
    media_path: Path,
    out_wav: Path,
    clean_voice: bool = True,
    start_sec: Optional[float] = None,
    duration_sec: Optional[float] = None,
) -> None:
    """Crisp mono extraction (gentle highpass + dynaudnorm; preserves consonants & fast syllables)."""
    if not FFMPEG_BIN:
        raise RuntimeError("ffmpeg is not available.")
    cmd = [FFMPEG_BIN, "-nostdin", "-y", "-v", "error"]
    if start_sec is not None and start_sec > 0:
        cmd += ["-ss", f"{start_sec:.3f}"]
    cmd += ["-i", str(media_path)]
    if duration_sec is not None and duration_sec > 0:
        cmd += ["-t", f"{duration_sec:.3f}"]
    cmd += ["-vn"]
    if clean_voice:
        cmd += ["-af", "highpass=f=70,dynaudnorm=f=150:g=15"]
    cmd += ["-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(out_wav)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        fb = [FFMPEG_BIN, "-nostdin", "-y", "-v", "error"]
        if start_sec is not None and start_sec > 0:
            fb += ["-ss", f"{start_sec:.3f}"]
        fb += ["-i", str(media_path)]
        if duration_sec is not None and duration_sec > 0:
            fb += ["-t", f"{duration_sec:.3f}"]
        fb += ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav)]
        res2 = subprocess.run(fb, capture_output=True, text=True, timeout=120)
        if res2.returncode != 0:
            raise RuntimeError(f"Audio extraction failed: {res2.stderr.strip()[:240]}")


def _probe_audio_duration(media_path: Path) -> float:
    from .config import FFPROBE_BIN
    if not FFPROBE_BIN:
        return 0.0
    try:
        res = subprocess.run(
            [FFPROBE_BIN, "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", str(media_path)],
            capture_output=True, text=True, timeout=15,
        )
        return max(0.0, float((res.stdout or "0").strip()))
    except Exception:
        return 0.0


def _clean_words(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize punctuation, preserve real repeats, and strip runaway hallucination loops across ALL scripts."""
    if not words:
        return []

    # Step 1: Merge orphan punctuation tokens (e.g. ',') onto previous spoken word
    merged: list[dict[str, Any]] = []
    for w in words:
        txt = (w.get("text") or "").strip()
        if not txt:
            continue
        if _is_sound_cue(txt):
            merged.append({**w, "text": txt, "is_sfx": True})
            continue
        if _PURE_PUNCT_RE.match(txt):
            if merged and not merged[-1].get("is_sfx"):
                merged[-1]["text"] = merged[-1]["text"] + txt
                merged[-1]["end"] = max(float(merged[-1]["end"]), float(w.get("end") or merged[-1]["end"]))
            continue
        norm = _word_norm(txt)
        if not norm:
            continue
        merged.append({**w, "text": txt})

    # Step 2: Smart repeat suppression (never deletes legitimate non-Latin words or confirmed 2x repeats!)
    cleaned: list[dict[str, Any]] = []
    repeat_count = 0
    prev_norm = ""
    prev_sfx = ""
    for w in merged:
        if w.get("is_sfx"):
            sfx_key = w["text"].strip().lower()
            if sfx_key == prev_sfx and cleaned and cleaned[-1].get("is_sfx"):
                cleaned[-1]["end"] = max(float(cleaned[-1]["end"]), float(w.get("end") or cleaned[-1]["end"]))
                continue
            prev_sfx = sfx_key
            prev_norm = ""
            repeat_count = 0
            cleaned.append(w)
            continue
        prev_sfx = ""
        norm = _word_norm(w["text"])
        if norm and norm == prev_norm:
            repeat_count += 1
            dur_w = float(w.get("end") or 0.0) - float(w.get("start") or 0.0)
            allowed = 3 if bool(w.get("repeat_ok")) else 1  # allows 2x natural repeats; up to 4x if confirmed
            if repeat_count > allowed:
                continue
            # Drop ultra-tiny phantom echo duplicate (<0.07s) unless explicitly confirmed
            if repeat_count >= 2 and dur_w < 0.07 and not bool(w.get("repeat_ok")):
                continue
        else:
            prev_norm = norm
            repeat_count = 0
        cleaned.append(w)

    # Step 3: Drop 2-word alternating hallucination loop tails (universal Unicode safe!)
    final: list[dict[str, Any]] = []
    for w in cleaned:
        final.append(w)
        if len(final) >= 6 and all(not x.get("is_sfx") for x in final[-6:]):
            tail = [_word_norm(x["text"]) for x in final[-6:]]
            if all(tail) and tail[0:2] == tail[2:4] == tail[4:6]:
                if not (final[-1].get("repeat_ok") and final[-2].get("repeat_ok")):
                    final.pop()
                    final.pop()

    # Step 4: Guarantee strictly monotonic non-overlapping order and sane single-word durations
    final.sort(key=lambda x: float(x["start"]))
    for i, w in enumerate(final):
        s = max(0.0, float(w["start"]))
        e = max(s + 0.06, float(w["end"]))
        if not w.get("is_sfx") and (e - s) > 1.5:
            e = s + 1.5
        if i > 0:
            prev_e = float(final[i - 1]["end"])
            if s < prev_e:
                mid = round((s + prev_e) / 2.0, 3)
                final[i - 1]["end"] = round(max(float(final[i - 1]["start"]) + 0.06, mid), 3)
                s = float(final[i - 1]["end"])
                if e <= s:
                    e = s + 0.10
        w["start"] = round(s, 3)
        w["end"] = round(e, 3)
    return final


def _detect_audio_windows(wav_path: Path) -> tuple[float, list[tuple[float, float]]]:
    """Gunshot/BGM-resistant acoustic activity windows (20ms RMS with percentile-capped threshold)."""
    import wave
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if not raw or sr <= 0:
        return 0.0, []
    sig = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    dur = len(sig) / sr
    hop = max(1, int(sr * 0.02))  # 20ms frame
    n = len(sig) // hop
    if n < 2:
        return round(dur, 2), [(0.0, round(dur, 2))] if dur > 0 else []

    rms = np.sqrt(np.mean(sig[:n * hop].reshape(n, hop) ** 2, axis=1))
    noise = float(np.percentile(rms, 20))
    speech_ref = float(np.percentile(rms, 75))
    # Cap threshold so loud gunshots/screams never suppress quieter spoken Tamil syllables!
    thr = min(max(noise * 2.0, speech_ref * 0.35, 0.012), max(0.055, noise * 2.5))
    active = rms > thr

    segs: list[tuple[float, float]] = []
    in_s = False
    s0 = 0.0
    for i, a in enumerate(active):
        t = i * 0.02
        if a and not in_s:
            in_s = True
            s0 = t
        elif not a and in_s:
            if segs and s0 - segs[-1][1] < 0.30:
                segs[-1] = (segs[-1][0], t)
            else:
                segs.append((s0, t))
            in_s = False
    if in_s:
        segs.append((s0, dur))

    padded = [(round(max(0.0, a - 0.06), 2), round(min(dur, b + 0.06), 2)) for a, b in segs if b - a >= 0.16]
    merged: list[tuple[float, float]] = []
    for a, b in padded:
        if merged and a <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    # Keep prompt compact if a chunk still has many short pauses
    if len(merged) > 60:
        compact: list[tuple[float, float]] = []
        step = max(2, (len(merged) + 59) // 60)
        for i in range(0, len(merged), step):
            grp = merged[i:i + step]
            compact.append((grp[0][0], grp[-1][1]))
        merged = compact
    return round(dur, 2), merged


def _is_sound_cue(text: str) -> bool:
    t = (text or "").strip()
    return len(t) >= 3 and bool(re.fullmatch(r"\[[^\[\]]+\]", t))


def _gemini_model_order() -> list[str]:
    custom = os.environ.get("GEMINI_MODEL", "").strip()
    models = list(_DEFAULT_GEMINI_MODELS)
    if custom:
        models = [custom] + [m for m in models if m != custom]
    return models


def _call_gemini_json(
    prompt: str,
    audio_b64: str,
    mime: str,
    key: str,
    preferred_model: Optional[str] = None,
    timeout_sec: float = 20.0,
) -> tuple[Any, str]:
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime, "data": audio_b64}},
            ]
        }],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }
    models = _gemini_model_order()
    if preferred_model and preferred_model in models:
        models = [preferred_model] + [m for m in models if m != preferred_model]

    last_err = ""
    for model_name in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={key}"
        try:
            resp = _HTTP_CLIENT.post(url, json=payload, timeout=timeout_sec)
        except httpx.HTTPError as net_exc:
            # Fail over immediately to next healthy model instead of stalling
            last_err = f"{model_name} network: {net_exc}"
            continue

        if resp.status_code < 400:
            try:
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
                return json.loads(raw), model_name
            except Exception as parse_exc:
                last_err = f"{model_name} JSON parse: {parse_exc}"
                continue
        last_err = f"{model_name} ({resp.status_code}): {resp.text[:220]}"
    raise RuntimeError(f"Gemini API error: {last_err}")


def _encode_audio_mp3(wav_path: Path) -> tuple[bytes, str]:
    if FFMPEG_BIN:
        mp3_path = wav_path.with_suffix(".mp3")
        r = subprocess.run(
            [FFMPEG_BIN, "-nostdin", "-y", "-v", "error", "-i", str(wav_path),
             "-ac", "1", "-ar", "24000", "-b:a", "64k", str(mp3_path)],
            capture_output=True, timeout=60,
        )
        if r.returncode == 0 and mp3_path.is_file():
            return mp3_path.read_bytes(), "audio/mp3"
    return wav_path.read_bytes(), "audio/wav"


def _lang_rule_for(lang_id: str) -> str:
    lang_label = next((l["label"] for l in SUPPORTED_LANGUAGES if l["id"] == lang_id), lang_id)
    if lang_id in ("tanglish", "hinglish", "telugish", "manglish", "kannadish"):
        return (
            f"STRICT OUTPUT SCRIPT: Write ALL spoken dialogue in English/Roman letters (A-Z) ONLY as natural casual {lang_id.capitalize()}. "
            f"NEVER output Tamil/Hindi/Telugu/Malayalam/Kannada Unicode script (e.g. write 'inime iruppaannu nambittu irukkeenga', NOT 'இனிமே இருப்பான்னு நம்பிட்டு இருக்கீங்க'; "
            f"keep English words like 'bro', 'bot', 'live', 'game', 'help', 'sorry' in normal English spelling)."
        )
    if lang_id == "auto":
        return (
            "Write spoken dialogue in the exact language spoken (English in English; "
            "mixed Tamil/Hindi/Telugu/Malayalam/Kannada + English as natural casual Roman-script A-Z Tanglish/Hinglish)."
        )
    return f"Write spoken dialogue accurately in {lang_label}."


def _cues_to_words(
    cues: list[dict[str, Any]],
    windows: list[tuple[float, float]],
    dur: float,
    offset: float = 0.0,
) -> list[dict[str, Any]]:
    use_windows = 0 < len(windows) <= 60
    words: list[dict[str, Any]] = []
    for it in cues:
        if not isinstance(it, dict):
            continue
        txt = str(it.get("text") or "").strip()
        if not txt:
            continue
        repeat_ok = bool(it.get("repeat_ok", False))

        win_idx = it.get("win")
        ms = it.get("start")
        me = it.get("end")
        if use_windows and isinstance(win_idx, int) and 1 <= win_idx <= len(windows):
            ws, we = windows[win_idx - 1]
            s, e = ws, we
            if ms is not None and me is not None:
                try:
                    ms_f, me_f = float(ms), float(me)
                    if ws - 0.15 <= ms_f < me_f <= we + 0.15 and (me_f - ms_f) >= 0.12:
                        s = max(ws, ms_f)
                        e = min(we, me_f)
                except Exception:
                    pass
        else:
            try:
                s = max(0.0, float(ms or 0.0))
                e = max(s + 0.14, min(dur if dur > 0 else s + 2.0, float(me or s + 0.5)))
            except Exception:
                continue

        if _is_sound_cue(txt):
            words.append({
                "id": uuid.uuid4().hex[:8],
                "text": txt,
                "start": round(offset + s, 3),
                "end": round(offset + max(s + 0.25, e), 3),
                "is_sfx": True,
            })
            continue

        # Prefer model-provided word timestamps when valid & inside [s-0.1, e+0.1]
        raw_words = it.get("words")
        if isinstance(raw_words, list) and raw_words:
            valid_sub: list[dict[str, Any]] = []
            for rw in raw_words:
                if not isinstance(rw, dict):
                    continue
                rt = str(rw.get("text") or "").strip()
                if not rt:
                    continue
                try:
                    rs = max(s, float(rw.get("start")))
                    re_t = min(e, max(rs + 0.06, float(rw.get("end"))))
                except Exception:
                    valid_sub = []
                    break
                valid_sub.append({
                    "id": uuid.uuid4().hex[:8],
                    "text": rt,
                    "start": round(offset + rs, 3),
                    "end": round(offset + re_t, 3),
                    **({"is_sfx": True} if _is_sound_cue(rt) else {}),
                    **({"repeat_ok": True} if repeat_ok else {}),
                })
            if valid_sub:
                words.extend(valid_sub)
                continue

        # Split embedded [sound] cues cleanly from spoken dialogue
        parts = re.split(r"(\[[^\]]+\])", txt)
        non_empty = [p.strip() for p in parts if p.strip()]
        total_chars = max(1, sum(len(p) for p in non_empty))
        cur = s
        for p_idx, part in enumerate(non_empty):
            share = (e - s) * (len(part) / total_chars)
            pe = e if p_idx == len(non_empty) - 1 else min(e, cur + max(0.14, share))
            if _is_sound_cue(part):
                words.append({
                    "id": uuid.uuid4().hex[:8],
                    "text": part,
                    "start": round(offset + cur, 3),
                    "end": round(offset + max(cur + 0.22, pe), 3),
                    "is_sfx": True,
                })
            else:
                spread = _spread_segment_words(part, offset + cur, offset + pe)
                if repeat_ok:
                    for w_obj in spread:
                        w_obj["repeat_ok"] = True
                words.extend(spread)
            cur = pe
    return words


def _claude_polish_words(words: list[dict[str, Any]], lang_id: str, context: str = "") -> tuple[list[dict[str, Any]], bool]:
    """Optional Pass 3 text refinement via latest Claude model when ANTHROPIC_API_KEY is configured."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key or not words:
        return words, False

    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5").strip()
    lang_rule = _lang_rule_for(lang_id)
    compact = [
        {"i": i, "text": w["text"], "start": w["start"], "end": w["end"], "is_sfx": bool(w.get("is_sfx"))}
        for i, w in enumerate(words)
    ]
    prompt = (
        f"You are a senior native subtitle proofreader.\n"
        f"Video context: {context or 'short video clip'}\n"
        f"{lang_rule}\n"
        f"Review these word tokens in order:\n"
        f"- Fix clear typos, inconsistent Tanglish/Roman spelling, and misheard loanwords.\n"
        f"- Keep [sound] cues intact as-is.\n"
        f"- Check consecutive repeated words: only remove an obvious accidental duplicate (set text=\"\"), "
        f"keep genuine intentional repeats.\n"
        f"- Do NOT invent new sentences or change word count except clearing an accidental duplicate.\n"
        f"Return ONLY a JSON array of the exact same length ({len(compact)} items): "
        f'[{{"i": 0, "text": "corrected"}}]\n'
        f"{json.dumps(compact, ensure_ascii=False)}"
    )
    try:
        resp = _HTTP_CLIENT.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 2048,
                "temperature": 0.0,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=35.0,
        )
        if resp.status_code >= 400:
            return words, False
        blocks = resp.json().get("content") or []
        raw = "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
        parsed = json.loads(raw)
        if not isinstance(parsed, list) or len(parsed) != len(words):
            return words, False
        out: list[dict[str, Any]] = []
        for w_obj, patch in zip(words, parsed):
            if not isinstance(patch, dict):
                out.append(w_obj)
                continue
            nt = str(patch.get("text") if patch.get("text") is not None else w_obj["text"]).strip()
            if not nt:
                continue  # removed accidental duplicate
            out.append({**w_obj, "text": nt, "is_sfx": _is_sound_cue(nt)})
        return out or words, True
    except Exception:
        return words, False


def _transcribe_gemini_chunk(
    wav_path: Path,
    lang_id: str,
    key: str,
    two_pass: bool = True,
    offset: float = 0.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    dur, windows = _detect_audio_windows(wav_path)
    audio_bytes, mime = _encode_audio_mp3(wav_path)
    audio_b64 = base64.b64encode(audio_bytes).decode("ascii")
    lang_rule = _lang_rule_for(lang_id)

    win_lines = "\n".join(f"W{i + 1}: {s:.2f}s - {e:.2f}s" for i, (s, e) in enumerate(windows))
    use_windows = 0 < len(windows) <= 60
    win_block = (
        f"Real acoustic activity windows detected from the waveform:\n{win_lines}\n\n"
        if use_windows else ""
    )

    p1_prompt = (
        f"You are a Netflix SDH subtitle editor and native Tamil/English speaker.\n"
        f"Audio chunk duration: {dur:.2f}s.\n"
        f"{win_block}"
        f"STEP 1 — Understand full context first (gaming chat, meme clip, vlog, tutorial, music?).\n"
        f"STEP 2 — Transcribe EVERY distinct spoken phrase or prominent SFX on-time:\n"
        f"- {lang_rule}\n"
        f"- Split multiple phrases/speakers inside one acoustic window into separate short cues with tight start/end times.\n"
        f"- Pure non-speech sounds use brackets: [laughter], [gunshots], [music], [explosion], [screaming], [cheering], [sigh], [whoosh], [reload].\n"
        f"- ANTI-HALLUCINATION: NEVER loop or repeat the same word when unsure or during gunfire/music/silence. Skip empty noise.\n"
        f"- If speaker GENUINELY repeats a word intentionally (e.g. 'no no', 'vaa vaa', 'wait wait'), keep it and set \"repeat_ok\":true.\n"
        f"- NEVER output standalone punctuation like ',' or '.'.\n"
        f'Return ONLY JSON: {{"context":"1-line","cues":[{{"win":1,"start":0.00,"end":1.40,"text":"words or [SFX]","repeat_ok":false}}]}}'
    )

    p1_data, model_used = _call_gemini_json(p1_prompt, audio_b64, mime, key, timeout_sec=20.0)
    if isinstance(p1_data, dict):
        context = str(p1_data.get("context") or "").strip()
        p1_cues = p1_data.get("cues") or p1_data.get("words") or p1_data.get("segments") or []
    elif isinstance(p1_data, list):
        context = ""
        p1_cues = p1_data
    else:
        context = ""
        p1_cues = []

    best_cues = p1_cues
    passes_used = 1

    # Pass 2: Re-listen to the audio with Pass 1 draft to catch misheard words, repeats, and timing drift
    if two_pass and p1_cues:
        draft_compact = [
            {
                "win": c.get("win"),
                "start": c.get("start"),
                "end": c.get("end"),
                "text": c.get("text"),
                "repeat_ok": bool(c.get("repeat_ok", False)),
            }
            for c in p1_cues if isinstance(c, dict)
        ]
        p2_prompt = (
            f"You are a senior native subtitle QA editor doing a SECOND pass on this {dur:.2f}s audio.\n"
            f"Context: {context or 'short video clip'}\n"
            f"{win_block}"
            f"Pass 1 draft:\n{json.dumps(draft_compact, ensure_ascii=False)}\n\n"
            f"Re-listen closely and FIX:\n"
            f"1. Misheard words — {lang_rule}\n"
            f"2. REPEATED WORD AUDIT — check EVERY repeated word (inside a cue or across cues): keep with \"repeat_ok\":true ONLY if truly spoken twice; otherwise replace with the REAL spoken word or remove the duplicate.\n"
            f"3. ON-TIME SYNC — tighten start/end so every cue appears strictly when spoken.\n"
            f"4. Fill missed clear dialogue; keep pure SFX as [gunshots]/[music]/[screaming]. No standalone punctuation.\n"
            f'Return ONLY JSON: {{"context":"1-line","cues":[{{"win":1,"start":0.00,"end":1.40,"text":"verified or [SFX]","repeat_ok":false}}]}}'
        )
        try:
            p2_data, model_p2 = _call_gemini_json(
                p2_prompt, audio_b64, mime, key, preferred_model=model_used, timeout_sec=18.0
            )
            if isinstance(p2_data, dict):
                p2_cues = p2_data.get("cues") or p2_data.get("words") or p2_data.get("segments") or []
                if p2_data.get("context"):
                    context = str(p2_data["context"]).strip()
            elif isinstance(p2_data, list):
                p2_cues = p2_data
            else:
                p2_cues = []
            # Sanity guard: never accept an empty/collapsed Pass 2 that drops >60% of real Pass 1 cues
            if p2_cues and len(p2_cues) >= max(1, int(len(p1_cues) * 0.4)):
                best_cues = p2_cues
                passes_used = 2
                model_used = model_p2
        except Exception:
            pass  # Gracefully keep Pass 1 if Pass 2 times out or fails

    words = _cues_to_words(best_cues, windows, dur, offset=offset)
    meta = {"model": model_used, "passes": passes_used, "context": context}
    return words, meta


def _transcribe_gemini(media_path: Path, lang_id: str, two_pass: bool = True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    key = os.environ.get("GEMINI_API_KEY", "")
    total_dur = _probe_audio_duration(media_path)

    # Single-shot for clips <= 75s (fastest, full end-to-end context)
    if total_dur <= 75.0:
        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "audio.wav"
            _extract_wav_16k(media_path, wav_path, clean_voice=True)
            return _transcribe_gemini_chunk(wav_path, lang_id, key, two_pass=two_pass, offset=0.0)

    # Chunked overlapping transcription for longer videos (60s window, 2s overlap)
    chunk_len = 60.0
    overlap = 2.0
    stride = chunk_len - overlap
    all_words: list[dict[str, Any]] = []
    meta_out: dict[str, Any] = {"model": "", "passes": 1, "context": "", "chunks": 0}
    start = 0.0
    idx = 0
    while start < total_dur:
        dur_c = min(chunk_len, total_dur - start)
        if dur_c < 0.35:
            break
        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / f"chunk_{idx}.wav"
            _extract_wav_16k(media_path, wav_path, clean_voice=True, start_sec=start, duration_sec=dur_c)
            cw, cm = _transcribe_gemini_chunk(wav_path, lang_id, key, two_pass=two_pass, offset=start)
        keep_from = 0.0 if idx == 0 else (start + overlap * 0.5)
        keep_to = total_dur + 1.0 if (start + dur_c >= total_dur - 0.1) else (start + chunk_len - overlap * 0.5)
        for w in cw:
            mid = (float(w["start"]) + float(w["end"])) * 0.5
            if keep_from <= mid < keep_to:
                all_words.append(w)
        meta_out["model"] = cm.get("model") or meta_out["model"]
        meta_out["passes"] = max(meta_out["passes"], int(cm.get("passes") or 1))
        if not meta_out["context"] and cm.get("context"):
            meta_out["context"] = cm["context"]
        meta_out["chunks"] += 1
        if start + dur_c >= total_dur - 0.05:
            break
        start += stride
        idx += 1
    return all_words, meta_out


def _transcribe_api(wav_path: Path, provider: str, whisper_lang: Optional[str]) -> list[dict[str, Any]]:
    if provider == "groq":
        url = "https://api.groq.com/openai/v1/audio/transcriptions"
        key = os.environ.get("GROQ_API_KEY", "")
        model = "whisper-large-v3-turbo"
    else:
        url = "https://api.openai.com/v1/audio/transcriptions"
        key = os.environ.get("OPENAI_API_KEY", "")
        model = "whisper-1"

    data: dict[str, Any] = {
        "model": model,
        "response_format": "verbose_json",
        "timestamp_granularities[]": ["word", "segment"],
    }
    if whisper_lang:
        data["language"] = whisper_lang

    with wav_path.open("rb") as f:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {key}"},
            data=data,
            files={"file": (wav_path.name, f, "audio/wav")},
            timeout=180.0,
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"{provider} API error ({resp.status_code}): {resp.text[:200]}")

    payload = resp.json()
    words: list[dict[str, Any]] = []
    for w in payload.get("words") or []:
        txt = (w.get("word") or "").strip()
        if not txt:
            continue
        s = round(float(w.get("start") or 0.0), 3)
        e = round(max(float(w.get("end") or 0.0), s + 0.06), 3)
        words.append({"id": uuid.uuid4().hex[:8], "text": txt, "start": s, "end": e})
    if not words:
        for seg in payload.get("segments") or []:
            words.extend(_spread_segment_words(
                seg.get("text") or "",
                float(seg.get("start") or 0.0),
                float(seg.get("end") or 0.0),
            ))
    return words


_FW_MODELS: dict[str, Any] = {}


def _load_audio_f32(wav_path: Path):
    """Read mono PCM16 WAV into a float32 numpy array (bypasses PyAV completely)."""
    import wave
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _pick_local_model(requested: Optional[str]) -> str:
    env_model = os.environ.get("WHISPER_MODEL", "").strip()
    if env_model:
        return env_model
    if requested and requested not in ("", "default"):
        return requested
    turbo_cache = Path.home() / ".cache" / "huggingface" / "hub" / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"
    if turbo_cache.is_dir():
        return "turbo"
    return "small"


def _transcribe_local(wav_path: Path, whisper_lang: Optional[str], model_size: Optional[str] = None) -> list[dict[str, Any]]:
    from faster_whisper import WhisperModel  # type: ignore

    chosen = _pick_local_model(model_size)
    model = _FW_MODELS.get(chosen)
    if model is None:
        model = WhisperModel(
            chosen,
            device="cpu",
            compute_type="int8",
            cpu_threads=os.cpu_count() or 4,
        )
        _FW_MODELS[chosen] = model

    audio = _load_audio_f32(wav_path)
    segments, _ = model.transcribe(
        audio,
        language=whisper_lang,
        beam_size=5,
        best_of=5,
        temperature=0.0,
        repetition_penalty=1.18,
        no_repeat_ngram_size=3,
        compression_ratio_threshold=2.2,
        log_prob_threshold=-0.85,
        no_speech_threshold=0.62,
        condition_on_previous_text=False,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={
            "threshold": 0.35,
            "min_speech_duration_ms": 180,
            "min_silence_duration_ms": 380,
            "speech_pad_ms": 220,
        },
    )
    words: list[dict[str, Any]] = []
    for seg in segments:
        seg_text = (seg.text or "").strip()
        if not seg_text:
            continue
        if seg.avg_logprob < -1.05 and seg.no_speech_prob > 0.55:
            continue
        if seg_text.lower().strip(" .!,") in _HALLUCINATION_PHRASES:
            continue
        if getattr(seg, "words", None):
            for w in seg.words:
                txt = (w.word or "").strip()
                if not txt:
                    continue
                if getattr(w, "probability", 1.0) < 0.15:
                    continue
                s = round(float(w.start), 3)
                e = round(max(float(w.end), s + 0.06), 3)
                words.append({"id": uuid.uuid4().hex[:8], "text": txt, "start": s, "end": e})
        else:
            words.extend(_spread_segment_words(seg_text, float(seg.start), float(seg.end)))
    return words


def _spread_segment_words(text: str, start: float, end: float) -> list[dict[str, Any]]:
    raw_tokens = [t for t in text.strip().split() if t]
    # Merge standalone punctuation onto previous word instead of making orphan tokens!
    tokens: list[str] = []
    for tok in raw_tokens:
        if _PURE_PUNCT_RE.match(tok):
            if tokens:
                tokens[-1] += tok
            continue
        tokens.append(tok)
    if not tokens:
        return []
    dur = max(0.14, end - start)
    total_chars = max(1, sum(max(1, len(_word_norm(t))) for t in tokens))
    cur = start
    out: list[dict[str, Any]] = []
    for idx, tok in enumerate(tokens):
        weight = max(1, len(_word_norm(tok)))
        share = dur * (weight / total_chars)
        w_end = end if idx == len(tokens) - 1 else min(end, cur + max(0.06, share))
        out.append({
            "id": uuid.uuid4().hex[:8],
            "text": tok,
            "start": round(cur, 3),
            "end": round(max(cur + 0.06, w_end), 3),
        })
        cur = w_end
    return out


def _polish_romanized_with_llm(words: list[dict[str, Any]], lang_id: str) -> list[dict[str, Any]]:
    """Polish Roman transliteration (e.g. natural Tanglish) using Gemini or Groq."""
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    if not (gemini_key or groq_key) or not words:
        return words

    label = lang_id.capitalize()
    for start_i in range(0, len(words), 80):
        chunk = words[start_i:start_i + 80]
        raw_list = [w["text"] for w in chunk]
        prompt = (
            f"Convert each word in this JSON array into natural casual {label} written in Roman script "
            f"(English letters). Keep English words as-is. Fix misheard loanwords like bro, live, game. "
            f"Return ONLY a JSON array of the exact same length ({len(raw_list)} items), no markdown.\n"
            f"{json.dumps(raw_list, ensure_ascii=False)}"
        )
        try:
            if groq_key:
                resp = _HTTP_CLIENT.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}"},
                    json={
                        "model": "llama-3.3-70b-versatile",
                        "temperature": 0.1,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=30.0,
                )
                content = resp.json()["choices"][0]["message"]["content"].strip()
            else:
                resp = _HTTP_CLIENT.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent?key={gemini_key}",
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.0}},
                    timeout=18.0,
                )
                content = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
            parsed = json.loads(content)
            if isinstance(parsed, list) and len(parsed) == len(chunk):
                for w_obj, new_txt in zip(chunk, parsed):
                    if isinstance(new_txt, str) and new_txt.strip():
                        w_obj["text"] = new_txt.strip()
        except Exception:
            continue
    return words


def transcribe_media(
    media_path: Path,
    lang_id: str = "auto",
    model_size: Optional[str] = None,
    two_pass: bool = True,
) -> dict[str, Any]:
    lang_cfg = next((l for l in SUPPORTED_LANGUAGES if l["id"] == lang_id), SUPPORTED_LANGUAGES[0])
    engines = available_engines()

    if engines["gemini"]:
        engine = "gemini"
    elif engines["groq"]:
        engine = "groq"
    elif engines["openai"]:
        engine = "openai"
    elif engines["local"]:
        engine = "local"
    else:
        raise ValueError(
            "No transcription engine found. Install faster-whisper in Caption-da/.venv, "
            "set GEMINI_API_KEY / GROQ_API_KEY / OPENAI_API_KEY, or import an .srt file."
        )

    meta: dict[str, Any] = {"passes": 1, "model": engine, "context": "", "claude_polished": False}
    if engine == "gemini":
        words, g_meta = _transcribe_gemini(media_path, lang_id, two_pass=two_pass)
        meta.update(g_meta)
    else:
        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "audio.wav"
            _extract_wav_16k(media_path, wav_path, clean_voice=True)
            if engine in ("groq", "openai"):
                words = _transcribe_api(wav_path, engine, lang_cfg["whisper"])
            else:
                words = _transcribe_local(wav_path, lang_cfg["whisper"], model_size=model_size)

    if lang_cfg["romanize"] and words:
        has_native_script = any(
            not w.get("is_sfx") and any("\u0900" <= c <= "\u0DFF" for c in (w.get("text") or ""))
            for w in words
        )
        if engine != "gemini" or has_native_script:
            for w in words:
                if not w.get("is_sfx"):
                    w["text"] = romanize_word(w["text"], lang_id)
            words = _polish_romanized_with_llm(words, lang_id)

    words = _clean_words(words)

    if engines["claude"] and words:
        words, used_claude = _claude_polish_words(words, lang_id, context=meta.get("context", ""))
        if used_claude:
            meta["claude_polished"] = True
            words = _clean_words(words)

    return {
        "words": words,
        "engine": engine,
        "language": lang_id,
        "model": meta.get("model", engine),
        "passes": meta.get("passes", 1),
        "context": meta.get("context", ""),
        "claude_polished": meta.get("claude_polished", False),
    }


def parse_srt_or_vtt(raw_text: str) -> list[dict[str, Any]]:
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    text = re.sub(r"^WEBVTT[^\n]*\n+", "", text)
    blocks = re.split(r"\n{2,}", text.strip())
    ts_re = re.compile(
        r"(\d{1,2}:)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2})[,.](\d{3})"
    )

    def _to_sec(h: Optional[str], m: str, s: str, ms: str) -> float:
        hours = int(h[:-1]) if h else 0
        return hours * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    words: list[dict[str, Any]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        match = None
        ts_idx = -1
        for i, ln in enumerate(lines):
            m = ts_re.search(ln)
            if m:
                match = m
                ts_idx = i
                break
        if not match:
            continue
        start = _to_sec(match.group(1), match.group(2), match.group(3), match.group(4))
        end = _to_sec(match.group(5), match.group(6), match.group(7), match.group(8))
        cue_text = " ".join(re.sub(r"<[^>]+>", "", ln) for ln in lines[ts_idx + 1:]).strip()
        if cue_text and end > start:
            words.extend(_spread_segment_words(cue_text, start, end))
    return _clean_words(words)
