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


def detect_silences(media_path: Path, duration: float, style: str = "natural") -> list[dict[str, Any]]:
    """Run ffmpeg silencedetect and return reviewable cut ranges."""
    if not FFMPEG_BIN:
        return []
    cfg = STYLE_PRESETS.get(style, STYLE_PRESETS["natural"])
    cmd = [
        FFMPEG_BIN, "-hide_banner", "-nostats",
        "-i", str(media_path),
        "-af", f"silencedetect=noise={cfg['noise_db']}dB:d={cfg['min_silence']}",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    log = res.stderr or ""

    starts: list[float] = []
    cuts: list[dict[str, Any]] = []
    cur_start: float | None = None
    for line in log.splitlines():
        ms = re.search(r"silence_start:\s*([0-9.]+)", line)
        if ms:
            cur_start = float(ms.group(1))
            starts.append(cur_start)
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
    """Detect filler words, immediate stutters, and repeated phrase starts."""
    if not words:
        return []
    cuts: list[dict[str, Any]] = []

    def _norm(txt: str) -> str:
        return re.sub(r"[^a-z0-9\u0B80-\u0BFF\u0900-\u097F]", "", txt.lower())

    n = len(words)
    for i, w in enumerate(words):
        nw = _norm(w.get("text", ""))
        if not nw:
            continue
        if nw in FILLER_WORDS:
            cuts.append({
                "id": uuid.uuid4().hex[:8],
                "start": round(max(0.0, float(w["start"]) - 0.02), 3),
                "end": round(float(w["end"]) + 0.02, 3),
                "duration": round(float(w["end"]) - float(w["start"]) + 0.04, 3),
                "reason": "Filler",
                "words": w.get("text", ""),
                "enabled": True,
            })
            continue
        # Immediate stutter (same word repeated back-to-back within 0.6s)
        if i + 1 < n:
            nxt = words[i + 1]
            if nw == _norm(nxt.get("text", "")) and (float(nxt["start"]) - float(w["end"])) < 0.6:
                cuts.append({
                    "id": uuid.uuid4().hex[:8],
                    "start": round(float(w["start"]), 3),
                    "end": round(float(nxt["start"]), 3),
                    "duration": round(float(nxt["start"]) - float(w["start"]), 3),
                    "reason": "Stutter",
                    "words": w.get("text", ""),
                    "enabled": True,
                })

    # Simple 3-word phrase retake detection within next 12 words
    for i in range(max(0, n - 6)):
        tri = tuple(_norm(words[i + k]["text"]) for k in range(3))
        if not all(tri):
            continue
        for j in range(i + 3, min(n - 2, i + 14)):
            tri2 = tuple(_norm(words[j + k]["text"]) for k in range(3))
            if tri == tri2:
                phrase = " ".join(words[i + k]["text"] for k in range(j - i))
                cuts.append({
                    "id": uuid.uuid4().hex[:8],
                    "start": round(float(words[i]["start"]), 3),
                    "end": round(float(words[j]["start"]), 3),
                    "duration": round(float(words[j]["start"]) - float(words[i]["start"]), 3),
                    "reason": "Retake",
                    "words": phrase[:60],
                    "enabled": True,
                })
                break

    return cuts


def merge_cuts(raw_cuts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not raw_cuts:
        return []
    ordered = sorted(raw_cuts, key=lambda c: c["start"])
    merged: list[dict[str, Any]] = [dict(ordered[0])]
    for cur in ordered[1:]:
        prev = merged[-1]
        if cur["start"] <= prev["end"] + 0.08:
            prev["end"] = max(prev["end"], cur["end"])
            prev["duration"] = round(prev["end"] - prev["start"], 3)
            if cur["reason"] != prev["reason"] and cur["reason"] not in prev["reason"]:
                prev["reason"] = f"{prev['reason']} + {cur['reason']}"
            if cur.get("words") and cur["words"] not in prev.get("words", ""):
                prev["words"] = (prev.get("words", "") + " " + cur["words"]).strip()[:70]
        else:
            merged.append(dict(cur))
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
