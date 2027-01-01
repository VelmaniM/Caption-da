from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from .config import FFMPEG_BIN, fast_video_encode_args, probe_media


def build_enhance_filter(
    opts: dict[str, Any],
    target_w: Optional[int] = None,
    target_h: Optional[int] = None,
    target_fps: Optional[int] = None,
) -> str:
    """Build an ffmpeg video filter chain for 4K HD clarity, denoise, color pop, and smoothing."""
    clarity = max(0.0, min(1.0, float(opts.get("clarity", 0.55))))
    denoise = max(0.0, min(1.0, float(opts.get("denoise", 0.35))))
    contrast = max(0.8, min(1.4, float(opts.get("contrast", 1.08))))
    saturation = max(0.5, min(1.6, float(opts.get("saturation", 1.12))))
    brightness = max(-0.2, min(0.2, float(opts.get("brightness", 0.02))))
    smooth = bool(opts.get("smooth", False))
    upscale_4k = bool(opts.get("upscale_4k", False))

    filters: list[str] = []

    if denoise > 0.02:
        ls = round(1.0 + denoise * 2.5, 2)
        cs = round(0.8 + denoise * 2.0, 2)
        lt = round(2.0 + denoise * 3.5, 2)
        ct = round(1.5 + denoise * 3.0, 2)
        filters.append(f"hqdn3d={ls}:{cs}:{lt}:{ct}")

    if target_w and target_h:
        filters.append(f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={target_w}:{target_h}")
    elif upscale_4k:
        filters.append("scale='if(gte(iw,ih),-2,2160)':'if(gte(iw,ih),2160,-2)':flags=bicubic")

    if clarity > 0.02:
        amt = round(0.35 + clarity * 1.1, 2)
        filters.append(f"unsharp=3:3:{amt}:3:3:0.0")

    filters.append(f"eq=contrast={contrast:.2f}:saturation={saturation:.2f}:brightness={brightness:.2f}")

    # Fast 60fps conversion (20x faster than CPU minterpolate)
    if smooth:
        fps_out = target_fps if target_fps and target_fps >= 60 else 60
        filters.append(f"fps={fps_out}")
    elif target_fps:
        filters.append(f"fps={target_fps}")

    filters.append("format=yuv420p")
    return ",".join(filters)


def enhance_video_file(
    *,
    src_path: Path,
    out_path: Path,
    opts: dict[str, Any],
    duration: float = 0.0,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> Path:
    """Render an enhanced MP4 copy for real Before/After comparison and export."""
    if not FFMPEG_BIN:
        raise RuntimeError("ffmpeg is not available.")

    info = probe_media(src_path)
    out_w = 2160 if opts.get("upscale_4k") else int(info.get("width") or 1080)
    out_h = 3840 if opts.get("upscale_4k") else int(info.get("height") or 1920)
    vf = build_enhance_filter(opts)
    if on_progress:
        on_progress(10.0, "Enhancing (hardware accelerated)…")

    cmd = [
        FFMPEG_BIN, "-nostdin", "-y", "-v", "error",
        "-i", str(src_path),
        "-map", "0:v:0", "-map", "0:a:0?", "-sn",
        "-vf", vf,
        *fast_video_encode_args(out_w, out_h, high_quality=True),
        "-c:a", "copy",
        "-movflags", "+faststart",
        "-progress", "pipe:1",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if line.startswith("out_time_ms=") and duration > 0 and on_progress:
                try:
                    us = int(line.split("=", 1)[1].strip())
                    pct = min(97.0, 10.0 + 87.0 * ((us / 1_000_000.0) / duration))
                    on_progress(pct, f"Enhancing {int(pct)}%")
                except Exception:
                    pass
        rc = proc.wait()
        if rc != 0:
            err = (proc.stderr.read() if proc.stderr else "").strip()
            raise RuntimeError(f"Enhance failed: {err[:260]}")
    except Exception:
        proc.kill()
        proc.wait()
        raise

    if on_progress:
        on_progress(100.0, "Ready")
    return out_path
