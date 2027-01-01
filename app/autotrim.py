from __future__ import annotations

import re
import subprocess
import uuid
from pathlib import Path
from typing import Any

from .config import FFMPEG_BIN

FILLER_WORDS = {"um", "uh", "er", "ah", "hmm", "hm", "mm", "mhm", "erm", "uhh", "umm"}

STYLE_PRESETS = {
    "tight": {"min_silence": 0.35, "pad": 0.08, "noise_db": -32},
    "natural": {"min_silence": 0.55, "pad": 0.12, "noise_db": -34},
    "gentle": {"min_silence": 0.90, "pad": 0.18, "noise_db": -36},
}

_NORM_RE = re.compile(r"[^\w\u0900-\u0DFF\u3040-\u9FFF\uAC00-\uD7AF\u0600-\u06FF]")


def _norm_token(txt: str) -> str:
    return _NORM_RE.sub("", (txt or "").lower())


def _is_sfx_word(w: dict[str, Any]) -> bool:
    t = str(w.get("text") or "").strip()
    return bool(w.get("is_sfx")) or (len(t) >= 3 and t.startswith("[") and t.endswith("]"))


def detect_silences(media_path: Path, duration: float, style: str = "natural") -> list[dict[str, Any]]:
    """Run ffmpeg silencedetect and return reviewable cut ranges."""
    if not FFMPEG_BIN:
        return []
    cfg = STYLE_PRESETS.get(style, STYLE_PRESETS["natural"])
    cmd = [
        FFMPEG_BIN, "-nostdin", "-hide_banner", "-nostats",
        "-i", str(media_path),
        "-af", f"silencedetect=noise={cfg['noise_db']}dB:d={cfg['min_silence']}",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    log = res.stderr or ""

    cuts: list[dict[str, Any]] = []
    cur_start: float | None = None
    for line in log.splitlines():
        ms = re.search(r"silence_start:\s*([0-9.]+)", line)
        if ms:
            cur_start = float(ms.group(1))
            continue
        me = re.search(r"silence_end:\s*([0-9.]+)", line)
        if me and cur_start is not None:
            raw_end = float(me.group(1))
            s = cur_start + (cfg["pad"] if cur_start > 0.05 else 0.0)
            e = raw_end - (cfg["pad"] if raw_end < duration - 0.05 else 0.0)
            if e - s >= 0.28:
                cuts.append({
                    "id": uuid.uuid4().hex[:8],
                    "start": round(max(0.0, s), 3),
                    "end": round(min(duration, e), 3),
                    "duration": round(e - s, 3),
                    "reason": "Silence",
                    "words": "",
                    "enabled": True,
                })
            cur_start = None
    if cur_start is not None and duration - cur_start >= cfg["min_silence"]:
        s = cur_start + cfg["pad"]
        if duration - s >= 0.28:
            cuts.append({
                "id": uuid.uuid4().hex[:8],
                "start": round(s, 3),
                "end": round(duration, 3),
                "duration": round(duration - s, 3),
                "reason": "Silence",
                "words": "",
                "enabled": True,
            })
    return cuts


def detect_word_cuts(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect filler words, hesitation stutters, and repeated phrase retakes without cutting intentional repeats."""
    if not words:
        return []
    cuts: list[dict[str, Any]] = []
    speech_words = [w for w in words if not _is_sfx_word(w) and _norm_token(w.get("text", ""))]
    n = len(speech_words)

    for i, w in enumerate(speech_words):
        nw = _norm_token(w.get("text", ""))
        ws = float(w.get("start") or 0.0)
        we = float(w.get("end") or ws)
        if nw in FILLER_WORDS:
            cuts.append({
                "id": uuid.uuid4().hex[:8],
                "start": round(max(0.0, ws - 0.02), 3),
                "end": round(we + 0.02, 3),
                "duration": round(max(0.04, we - ws + 0.04), 3),
                "reason": "Filler",
                "words": w.get("text", ""),
                "enabled": True,
            })
            continue
        # Repeated back-to-back word: only auto-enable clipped hesitation stutters!
        if i + 1 < n:
            nxt = speech_words[i + 1]
            ns = float(nxt.get("start") or 0.0)
            gap = ns - we
            if nw == _norm_token(nxt.get("text", "")) and gap < 0.6:
                is_hesitation = (we - ws) < 0.22 and gap < 0.18 and not bool(w.get("repeat_ok"))
                cuts.append({
                    "id": uuid.uuid4().hex[:8],
                    "start": round(ws, 3),
                    "end": round(ns, 3),
                    "duration": round(max(0.04, ns - ws), 3),
                    "reason": "Stutter" if is_hesitation else "Repeat (review)",
                    "words": w.get("text", ""),
                    "enabled": is_hesitation,
                })

    # 3-word phrase retake detection within next 14 words
    for i in range(max(0, n - 6)):
        tri = tuple(_norm_token(speech_words[i + k]["text"]) for k in range(3))
        if not all(tri):
            continue
        for j in range(i + 3, min(n - 2, i + 14)):
            tri2 = tuple(_norm_token(speech_words[j + k]["text"]) for k in range(3))
            if tri == tri2:
                phrase = " ".join(speech_words[i + k]["text"] for k in range(j - i))
                ws = float(speech_words[i]["start"])
                ns = float(speech_words[j]["start"])
                if ns > ws:
                    cuts.append({
                        "id": uuid.uuid4().hex[:8],
                        "start": round(ws, 3),
                        "end": round(ns, 3),
                        "duration": round(ns - ws, 3),
                        "reason": "Retake",
                        "words": phrase[:60],
                        "enabled": True,
                    })
                break

    return cuts


def merge_cuts(raw_cuts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not raw_cuts:
        return []
    ordered = sorted(raw_cuts, key=lambda c: (not c.get("enabled", True), c["start"]))
    # Merge enabled cuts separately so disabled review-only repeats don't swallow real silence cuts!
    enabled = sorted([dict(c) for c in ordered if c.get("enabled", True)], key=lambda c: c["start"])
    disabled = sorted([dict(c) for c in ordered if not c.get("enabled", True)], key=lambda c: c["start"])

    merged: list[dict[str, Any]] = []
    if enabled:
        merged.append(enabled[0])
        for cur in enabled[1:]:
            prev = merged[-1]
            if cur["start"] <= prev["end"] + 0.08:
                prev["end"] = max(prev["end"], cur["end"])
                prev["duration"] = round(prev["end"] - prev["start"], 3)
                if cur["reason"] != prev["reason"] and cur["reason"] not in prev["reason"]:
                    prev["reason"] = f"{prev['reason']} + {cur['reason']}"
                if cur.get("words") and cur["words"] not in prev.get("words", ""):
                    prev["words"] = (prev.get("words", "") + " " + cur["words"]).strip()[:70]
            else:
                merged.append(cur)

    # Keep review-only cuts that don't overlap an already-enabled cut
    for d in disabled:
        if not any(d["start"] < m["end"] and d["end"] > m["start"] for m in merged):
            merged.append(d)

    merged.sort(key=lambda c: c["start"])
    return merged


def run_autotrim(
    media_path: Path,
    duration: float,
    words: list[dict[str, Any]],
    style: str = "natural",
) -> list[dict[str, Any]]:
    silences = detect_silences(media_path, duration, style=style)
    word_cuts = detect_word_cuts(words)
    return merge_cuts(silences + word_cuts)


def keep_segments_from_cuts(duration: float, cuts: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Invert enabled cut ranges into kept (start, end) segments."""
    active = sorted(
        [(float(c["start"]), float(c["end"])) for c in cuts if c.get("enabled", True) and float(c["end"]) > float(c["start"])],
        key=lambda x: x[0],
    )
    if not active:
        return [(0.0, duration)]
    keeps: list[tuple[float, float]] = []
    cur = 0.0
    for s, e in active:
        s = max(cur, min(duration, s))
        e = max(s, min(duration, e))
        if s - cur >= 0.08:
            keeps.append((round(cur, 3), round(s, 3)))
        cur = max(cur, e)
    if duration - cur >= 0.08:
        keeps.append((round(cur, 3), round(duration, 3)))
    return keeps or [(0.0, duration)]


def remap_time(t: float, keeps: list[tuple[float, float]]) -> float | None:
    acc = 0.0
    for s, e in keeps:
        if t < s:
            return None
        if s <= t <= e:
            return acc + (t - s)
        acc += e - s
    return None
