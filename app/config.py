from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOADS_DIR = BASE_DIR / "uploads"
EXPORTS_DIR = BASE_DIR / "exports"
FONTS_DIR = BASE_DIR / "fonts"
STATIC_DIR = BASE_DIR / "static"
PROJECTS_DIR = BASE_DIR / "uploads" / ".projects"

for _d in (UPLOADS_DIR, EXPORTS_DIR, FONTS_DIR, PROJECTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.is_file():
        return
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


_load_dotenv()


def init_ffmpeg() -> tuple[Optional[str], Optional[str]]:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        try:
            import static_ffmpeg

            static_ffmpeg.add_paths()
        except Exception:
            pass
        ffmpeg_bin = shutil.which("ffmpeg")
        ffprobe_bin = shutil.which("ffprobe")
    return ffmpeg_bin, ffprobe_bin


FFMPEG_BIN, FFPROBE_BIN = init_ffmpeg()


def _detect_hw_h264() -> bool:
    if not FFMPEG_BIN:
        return False
    try:
        r = subprocess.run([FFMPEG_BIN, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5)
        return "h264_videotoolbox" in (r.stdout or "")
    except Exception:
        return False


HAS_VIDEOTOOLBOX = _detect_hw_h264()


def fast_video_encode_args(width: int, height: int, high_quality: bool = True) -> list[str]:
    """Return Apple M1 VideoToolbox hardware args (5-10x faster) with fast x264 fallback."""
    pixels = max(1, int(width) * int(height))
    if HAS_VIDEOTOOLBOX:
        if pixels >= 2160 * 3000:
            br = "34M" if high_quality else "28M"
        elif pixels >= 1080 * 1600:
            br = "16M" if high_quality else "12M"
        else:
            br = "8M" if high_quality else "6M"
        return ["-c:v", "h264_videotoolbox", "-b:v", br, "-allow_sw", "1", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast" if high_quality else "ultrafast", "-crf", "18" if high_quality else "20", "-threads", "0", "-pix_fmt", "yuv420p"]

SUPPORTED_LANGUAGES = [
    {"id": "auto", "label": "Auto Detect", "whisper": None, "romanize": False},
    {"id": "tanglish", "label": "Tanglish", "whisper": "ta", "romanize": True},
    {"id": "english", "label": "English", "whisper": "en", "romanize": False},
    {"id": "tamil", "label": "தமிழ் (Tamil)", "whisper": "ta", "romanize": False},
    {"id": "hinglish", "label": "Hinglish", "whisper": "hi", "romanize": True},
    {"id": "hindi", "label": "हिन्दी (Hindi)", "whisper": "hi", "romanize": False},
    {"id": "telugish", "label": "Telugish", "whisper": "te", "romanize": True},
    {"id": "telugu", "label": "తెలుగు (Telugu)", "whisper": "te", "romanize": False},
    {"id": "manglish", "label": "Manglish", "whisper": "ml", "romanize": True},
    {"id": "malayalam", "label": "മലയാളം", "whisper": "ml", "romanize": False},
    {"id": "kannadish", "label": "Kannadish", "whisper": "kn", "romanize": True},
    {"id": "kannada", "label": "ಕನ್ನಡ", "whisper": "kn", "romanize": False},
    {"id": "spanish", "label": "Español", "whisper": "es", "romanize": False},
    {"id": "french", "label": "Français", "whisper": "fr", "romanize": False},
    {"id": "german", "label": "Deutsch", "whisper": "de", "romanize": False},
    {"id": "japanese", "label": "日本語", "whisper": "ja", "romanize": False},
    {"id": "korean", "label": "한국어", "whisper": "ko", "romanize": False},
    {"id": "arabic", "label": "العربية", "whisper": "ar", "romanize": False},
]

MEDIA_EXTS = {
    ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi",
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg",
}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
FONT_EXTS = {".ttf", ".otf"}


def probe_media(path: Path) -> dict[str, Any]:
    """Extract duration, dimensions, fps, and audio/video presence via ffprobe."""
    if not FFPROBE_BIN:
        return {"duration": 0.0, "width": 1080, "height": 1920, "fps": 30.0, "has_video": True, "has_audio": True}
    cmd = [
        FFPROBE_BIN, "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
        "-of", "json", str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise ValueError("Could not read media file.")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = 30.0
    if v_stream and v_stream.get("r_frame_rate"):
        raw = v_stream["r_frame_rate"]
        if "/" in raw:
            num, den = raw.split("/", 1)
            try:
                d = float(den)
                if d > 0:
                    fps = round(min(120.0, max(1.0, float(num) / d)), 3)
            except ValueError:
                pass

    return {
        "duration": round(float(fmt.get("duration") or 0.0), 3),
        "width": int(v_stream.get("width") or 1080) if v_stream else 1080,
        "height": int(v_stream.get("height") or 1920) if v_stream else 1920,
        "fps": fps,
        "has_video": v_stream is not None and path.suffix.lower() not in AUDIO_EXTS,
        "has_audio": a_stream is not None,
    }


_FONT_META = {
    "Poppins-ExtraBold.ttf": ("Poppins ExtraBold", 800),
    "Poppins-Bold.ttf": ("Poppins Bold", 700),
    "Montserrat-Black.ttf": ("Montserrat Black", 900),
    "Anton-Regular.ttf": ("Anton Impact", 400),
    "BebasNeue-Regular.ttf": ("Bebas Neue", 400),
    "Bangers-Regular.ttf": ("Bangers Comic", 400),
    "ArchivoBlack-Regular.ttf": ("Archivo Black", 400),
    "Oswald-Bold.ttf": ("Oswald Bold", 700),
    "SpaceGrotesk-Bold.ttf": ("Space Grotesk", 700),
    "PlayfairDisplay-Bold.ttf": ("Playfair Serif", 800),
    "RubikMonoOne-Regular.ttf": ("Rubik Mono", 400),
    "PermanentMarker-Regular.ttf": ("Marker Brush", 400),
    "NotoSansTamil-Bold.ttf": ("Noto Tamil Bold", 700),
}


def list_custom_fonts() -> list[dict[str, Any]]:
    fonts: list[dict[str, Any]] = []
    # Keep curated creator fonts first in clean order
    ordered = list(_FONT_META.keys())
    seen: set[str] = set()
    for name in ordered:
        p = FONTS_DIR / name
        if p.is_file():
            label, weight = _FONT_META[name]
            fonts.append({"id": name, "label": label, "weight": weight, "url": f"/fonts/{name}"})
            seen.add(name)
    for p in sorted(FONTS_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in FONT_EXTS and p.name not in seen:
            label = p.stem.replace("-", " ").replace("_", " ")
            fonts.append({"id": p.name, "label": label, "weight": 700, "url": f"/fonts/{p.name}"})
    return fonts
