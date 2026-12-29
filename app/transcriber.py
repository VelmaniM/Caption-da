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
    "அய்யோ": "aiyyo", "ஆனா": "aana", "ஆனா": "aana", "கூட": "kooda", "தான்": "dhaan",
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
        "groq": bool(os.environ.get("GROQ_API_KEY")),
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "local": has_fw,
    }


_HTTP_CLIENT = httpx.Client(timeout=90.0)


def _extract_wav_16k(media_path: Path, out_wav: Path, clean_voice: bool = True) -> None:
    """Crisp mono extraction (gentle highpass + dynaudnorm; preserves high-frequency consonants)."""
    if not FFMPEG_BIN:
        raise RuntimeError("ffmpeg is not available.")
    cmd = [FFMPEG_BIN, "-y", "-v", "error", "-i", str(media_path), "-vn"]
    if clean_voice:
        cmd += ["-af", "highpass=f=70,dynaudnorm=f=150:g=15"]
    cmd += ["-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(out_wav)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        fb = [
            FFMPEG_BIN, "-y", "-v", "error",
            "-i", str(media_path), "-vn",
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav),
        ]
        res2 = subprocess.run(fb, capture_output=True, text=True)
        if res2.returncode != 0:
            raise RuntimeError(f"Audio extraction failed: {res2.stderr.strip()[:240]}")


def _clean_words(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip Whisper hallucination loops (e.g. 'paarkkum paarkkum paarkkum...') and junk."""
    if not words:
        return []
    cleaned: list[dict[str, Any]] = []
    repeat_count = 0
    prev_norm = ""

    for w in words:
        txt = (w.get("text") or "").strip()
        if not txt:
            continue
        norm = re.sub(r"[^a-z0-9\u0B80-\u0BFF\u0900-\u097F]", "", txt.lower())
        if not norm:
            continue
        if norm == prev_norm:
            repeat_count += 1
            if repeat_count >= 2:
                # Never allow 3+ identical consecutive word loops
                continue
        else:
            prev_norm = norm
            repeat_count = 0
        cleaned.append(w)

    # Drop 2-word alternating loop tails (e.g. "varu paaru varu paaru varu paaru")
    final: list[dict[str, Any]] = []
    for w in cleaned:
        final.append(w)
        if len(final) >= 6:
            tail = [re.sub(r"[^a-z0-9\u0B80-\u0BFF]", "", x["text"].lower()) for x in final[-6:]]
            if tail[0:2] == tail[2:4] == tail[4:6]:
                final.pop()
                final.pop()
    return final


def _detect_audio_windows(wav_path: Path) -> tuple[float, list[tuple[float, float]]]:
    """Measure real acoustic speech/sound activity windows (20ms RMS envelope)."""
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
        return dur, [(0.0, round(dur, 2))] if dur > 0 else []
    rms = np.sqrt(np.mean(sig[:n * hop].reshape(n, hop) ** 2, axis=1))
    noise = float(np.percentile(rms, 25))
    peak = float(np.percentile(rms, 95))
    thr = max(noise * 2.2, peak * 0.14, 0.010)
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
            if segs and s0 - segs[-1][1] < 0.24:
                segs[-1] = (segs[-1][0], t)
            else:
                segs.append((s0, t))
            in_s = False
    if in_s:
        segs.append((s0, dur))
    segs = [(round(a, 2), round(b, 2)) for a, b in segs if b - a >= 0.18]
    # Keep prompt compact for very long videos (max 80 windows)
    if len(segs) > 80:
        merged: list[tuple[float, float]] = []
        step = max(2, (len(segs) + 79) // 80)
        for i in range(0, len(segs), step):
            grp = segs[i:i + step]
            merged.append((grp[0][0], grp[-1][1]))
        segs = merged
    return round(dur, 2), segs


def _is_sound_cue(text: str) -> bool:
    t = (text or "").strip()
    return len(t) >= 3 and t.startswith("[") and t.endswith("]")


def _transcribe_gemini(wav_path: Path, lang_id: str) -> list[dict[str, Any]]:
    """Netflix-grade SDH captions locked to real acoustic windows via Gemini 3 Flash."""
    key = os.environ.get("GEMINI_API_KEY", "")
    dur, windows = _detect_audio_windows(wav_path)

    # Encode crisp 24kHz 64kbps mono MP3 (~150KB for 20s)
    mime = "audio/wav"
    audio_bytes = wav_path.read_bytes()
    if FFMPEG_BIN:
        mp3_path = wav_path.with_suffix(".mp3")
        r = subprocess.run(
            [FFMPEG_BIN, "-y", "-v", "error", "-i", str(wav_path), "-ac", "1", "-ar", "24000", "-b:a", "64k", str(mp3_path)],
            capture_output=True,
        )
        if r.returncode == 0 and mp3_path.is_file():
            audio_bytes = mp3_path.read_bytes()
            mime = "audio/mp3"

    audio_b64 = base64.b64encode(audio_bytes).decode("ascii")
    lang_label = next((l["label"] for l in SUPPORTED_LANGUAGES if l["id"] == lang_id), lang_id)
    if lang_id in ("tanglish", "hinglish", "telugish", "manglish", "kannadish"):
        lang_rule = (
            f"Write spoken dialogue in natural, accurate {lang_id.capitalize()} "
            f"(regional words written cleanly in English/Roman letters, English words in normal English spelling)."
        )
    elif lang_id == "auto":
        lang_rule = (
            "Write spoken dialogue in the exact language spoken (English in English; "
            "mixed Tamil/Hindi+English as natural casual Roman-script Tanglish/Hinglish)."
        )
    else:
        lang_rule = f"Write spoken dialogue accurately in {lang_label}."

    win_lines = "\n".join(f"W{i + 1}: {s:.2f}s - {e:.2f}s" for i, (s, e) in enumerate(windows))
    use_windows = 0 < len(windows) <= 80

    if use_windows:
        prompt = (
            f"You are a Netflix SDH subtitle editor and native Tamil/English speaker.\n"
            f"Total audio duration: {dur:.2f}s.\n"
            f"These are the EXACT real acoustic sound/voice windows detected in the waveform:\n"
            f"{win_lines}\n\n"
            f"For EACH window that has speech or a noticeable non-speech sound:\n"
            f"- {lang_rule}\n"
            f"- If a window has ONLY a non-speech sound (no words), label it in square brackets like Netflix SDH: "
            f"[laughter], [gunshots], [music], [explosion], [screaming], [cheering], [sigh], [gasp], [footsteps], [reload], [beep], [applause].\n"
            f"- If speech and a clear sound occur together in a window, write the spoken text and keep the cue separate if needed (e.g. text='...' and sound='[laughter]' or omitted).\n"
            f"- Do NOT invent words for pure noise/silence — skip empty windows.\n"
            f"- CRITICAL: Only emit text that is ACTUALLY heard inside that exact window timestamp.\n"
            f"Return ONLY a JSON array of objects:\n"
            f'[{{"win": 1, "start": 0.00, "end": 1.42, "text": "exact words or [sound]"}}]'
        )
    else:
        prompt = (
            f"You are a Netflix SDH subtitle editor and native Tamil/English speaker.\n"
            f"Total audio duration: {dur:.2f}s.\n"
            f"{lang_rule}\n"
            f"Include Netflix-style sound descriptions in square brackets for prominent non-speech sounds "
            f"like [laughter], [gunshots], [music], [explosion], [sigh], [gasp], [cheering].\n"
            f"Return ONLY JSON array: "
            f'[{{"start": 0.12, "end": 1.45, "text": "exact words or [sound]"}}]'
        )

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
    resp = None
    last_err = ""
    for model_name in ("gemini-3-flash-preview", "gemini-3.5-flash", "gemini-flash-latest", "gemini-3.5-flash-lite"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={key}"
        for _attempt in range(2):
            try:
                resp = _HTTP_CLIENT.post(url, json=payload, timeout=90.0)
                break
            except httpx.HTTPError as net_exc:
                last_err = f"{model_name} network: {net_exc}"
                resp = None
        if resp is not None and resp.status_code < 400:
            break
        if resp is not None:
            last_err = f"{model_name} ({resp.status_code}): {resp.text[:200]}"
    if resp is None or resp.status_code >= 400:
        raise RuntimeError(f"Gemini API error: {last_err}")

    raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
    parsed = json.loads(raw)
    items = parsed.get("words", parsed) if isinstance(parsed, dict) else parsed

    words: list[dict[str, Any]] = []
    for it in items:
        txt = str(it.get("text") or "").strip()
        if not txt:
            continue
        # Strictly lock timestamps inside the REAL measured acoustic window!
        win_idx = it.get("win")
        if use_windows and isinstance(win_idx, int) and 1 <= win_idx <= len(windows):
            ws, we = windows[win_idx - 1]
            s = ws
            e = we
            # Allow tighter sub-range from model only if it lies strictly inside [ws, we]
            ms = it.get("start")
            me = it.get("end")
            if ms is not None and me is not None:
                try:
                    ms_f, me_f = float(ms), float(me)
                    if ws <= ms_f < me_f <= we + 0.05 and (me_f - ms_f) >= 0.16:
                        s, e = ms_f, min(we, me_f)
                except Exception:
                    pass
        else:
            s = max(0.0, float(it.get("start") or 0.0))
            e = max(s + 0.16, min(dur if dur > 0 else s + 2.0, float(it.get("end") or s + 0.4)))

        if _is_sound_cue(txt):
            words.append({
                "id": uuid.uuid4().hex[:8],
                "text": txt,
                "start": round(s, 3),
                "end": round(max(s + 0.35, e), 3),
                "is_sfx": True,
            })
        else:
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
                        "start": round(cur, 3),
                        "end": round(max(cur + 0.25, pe), 3),
                        "is_sfx": True,
                    })
                else:
                    words.extend(_spread_segment_words(part, cur, pe))
                cur = pe

    # Guarantee strictly monotonic non-overlapping order
    words.sort(key=lambda w: float(w["start"]))
    for i in range(1, len(words)):
        prev_e = float(words[i - 1]["end"])
        if float(words[i]["start"]) < prev_e:
            mid = round((float(words[i]["start"]) + prev_e) / 2.0, 3)
            words[i - 1]["end"] = max(float(words[i - 1]["start"]) + 0.06, mid)
            words[i]["start"] = words[i - 1]["end"]
            if float(words[i]["end"]) <= float(words[i]["start"]):
                words[i]["end"] = round(float(words[i]["start"]) + 0.12, 3)
    return words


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
            timeout=300.0,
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
    """Read 16kHz mono PCM16 WAV into a float32 numpy array (bypasses PyAV completely)."""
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
    # Prefer large-v3-turbo if cached locally for maximum Tamil/English/Tanglish accuracy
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
        # Reject low-confidence hallucinated segments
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
    tokens = [t for t in text.strip().split() if t]
    if not tokens:
        return []
    dur = max(0.2, end - start)
    total_chars = max(1, sum(len(t) for t in tokens))
    cur = start
    out: list[dict[str, Any]] = []
    for idx, tok in enumerate(tokens):
        share = dur * (len(tok) / total_chars)
        w_end = end if idx == len(tokens) - 1 else min(end, cur + max(0.06, share))
        out.append({
            "id": uuid.uuid4().hex[:8],
            "text": tok,
            "start": round(cur, 3),
            "end": round(max(cur + 0.05, w_end), 3),
        })
        cur = w_end
    return out


def _polish_romanized_with_llm(words: list[dict[str, Any]], lang_id: str) -> list[dict[str, Any]]:
    """Optionally polish Roman transliteration (e.g. natural Tanglish) using Gemini or Groq."""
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
                resp = httpx.post(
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
                resp = httpx.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent?key={gemini_key}",
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=30.0,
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


def transcribe_media(media_path: Path, lang_id: str = "auto", model_size: Optional[str] = None) -> dict[str, Any]:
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

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "audio.wav"
        _extract_wav_16k(media_path, wav_path, clean_voice=True)
        if engine == "gemini":
            words = _transcribe_gemini(wav_path, lang_id)
        elif engine in ("groq", "openai"):
            words = _transcribe_api(wav_path, engine, lang_cfg["whisper"])
        else:
            words = _transcribe_local(wav_path, lang_cfg["whisper"], model_size=model_size)

    if engine != "gemini" and lang_cfg["romanize"] and words:
        for w in words:
            w["text"] = romanize_word(w["text"], lang_id)
        words = _polish_romanized_with_llm(words, lang_id)

    words = _clean_words(words)
    return {"words": words, "engine": engine, "language": lang_id}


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
    return words
