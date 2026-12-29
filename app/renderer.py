from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .autotrim import keep_segments_from_cuts, remap_time
from .config import FFMPEG_BIN, FONTS_DIR, fast_video_encode_args


def _hex_to_rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    c = (color or "#FFFFFF").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)
    except Exception:
        return (255, 255, 255, alpha)


def _format_srt_ts(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


def build_caption_groups(words: list[dict[str, Any]], words_per_line: int = 3) -> list[dict[str, Any]]:
    """Group word-timed tokens into crisp punchy caption blocks; keep [sound] SDH cues separate."""
    wpl = max(1, min(8, int(words_per_line or 3)))
    groups: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    for i, w in enumerate(words):
        txt = (w.get("text") or "").strip()
        if not txt:
            continue
        is_sfx = bool(w.get("is_sfx")) or (txt.startswith("[") and txt.endswith("]"))
        if is_sfx:
            if cur:
                groups.append({"start": float(cur[0]["start"]), "end": float(cur[-1]["end"]), "words": list(cur)})
                cur = []
            groups.append({"start": float(w["start"]), "end": float(w["end"]), "words": [w], "is_sfx": True})
            continue
        cur.append(w)
        gap = (float(words[i + 1]["start"]) - float(w["end"])) if i + 1 < len(words) else 999.0
        ends_sentence = txt.endswith((".", "!", "?", "।"))
        if len(cur) >= wpl or ends_sentence or gap > 0.45:
            groups.append({
                "start": float(cur[0]["start"]),
                "end": float(cur[-1]["end"]),
                "words": list(cur),
            })
            cur = []
    if cur:
        groups.append({
            "start": float(cur[0]["start"]),
            "end": float(cur[-1]["end"]),
            "words": list(cur),
        })
    return groups


def export_srt(
    words: list[dict[str, Any]],
    words_per_line: int = 5,
    cuts: Optional[list[dict[str, Any]]] = None,
    duration: float = 0.0,
) -> str:
    """Generate clean SRT text, optionally remapping timestamps for Auto-Trim cuts."""
    mapped = words
    if cuts and duration > 0:
        keeps = keep_segments_from_cuts(duration, cuts)
        tmp: list[dict[str, Any]] = []
        for w in words:
            ns = remap_time(float(w["start"]), keeps)
            ne = remap_time(float(w["end"]), keeps)
            if ns is None or ne is None or ne <= ns:
                continue
            tmp.append({**w, "start": ns, "end": ne})
        mapped = tmp

    groups = build_caption_groups(mapped, words_per_line=words_per_line)
    lines: list[str] = []
    for idx, g in enumerate(groups, start=1):
        txt = " ".join(w["text"].strip() for w in g["words"]).strip()
        lines.append(f"{idx}\n{_format_srt_ts(g['start'])} --> {_format_srt_ts(g['end'])}\n{txt}\n")
    return "\n".join(lines).strip() + "\n"


def _apply_var_weight(font: ImageFont.FreeTypeFont, target_weight: int) -> None:
    try:
        axes = font.get_variation_axes()
        if not axes:
            return
        vals = []
        for ax in axes:
            name = (ax.get("name") or b"").decode("utf-8", errors="ignore").lower()
            lo = ax.get("minimum", 400)
            hi = ax.get("maximum", 700)
            if "weight" in name or "wght" in name:
                vals.append(max(lo, min(hi, target_weight)))
            else:
                vals.append(ax.get("default", hi))
        font.set_variation_by_axes(vals)
    except Exception:
        pass


def _resolve_font(font_id: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = []
    target_w = 800
    low = (font_id or "").lower()
    if "black" in low:
        target_w = 900
    elif "bold" in low or "display" in low or "grotesk" in low:
        target_w = 700

    if font_id:
        safe = Path(font_id).name
        candidates.append(FONTS_DIR / safe)
    candidates.extend([
        FONTS_DIR / "Poppins-ExtraBold.ttf",
        FONTS_DIR / "Poppins-Bold.ttf",
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
    ])
    for p in candidates:
        if p.is_file():
            try:
                f = ImageFont.truetype(str(p), size=size)
                _apply_var_weight(f, target_w)
                return f
            except Exception:
                continue
    return ImageFont.load_default()


def _ease_out_back(x: float) -> float:
    x = max(0.0, min(1.0, x))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + c1 * ((x - 1.0) ** 2)


def render_caption_frame(
    t: float,
    groups: list[dict[str, Any]],
    width: int,
    height: int,
    style: dict[str, Any],
    font_cache: dict[tuple[str, int], Any],
) -> Optional[Image.Image]:
    """Render a single transparent RGBA caption frame matching the live web Canvas preview."""
    active_group = None
    for g in groups:
        # Strict voice-locked display: never show captions early before speech starts!
        if g["start"] <= t <= g["end"] + 0.08:
            active_group = g
            break
    if not active_group:
        return None

    template = style.get("template", "punch")
    anim = style.get("animation", "pop")
    highlight = style.get("highlight", "color")
    font_id = style.get("font_id", "Poppins-ExtraBold.ttf")
    base_size = int(round((float(style.get("size", 56)) / 1080.0) * width))
    base_size = max(18, min(220, base_size))
    x_pct = float(style.get("x_pos", 50)) / 100.0
    y_pct = float(style.get("y_pos", 74)) / 100.0
    stroke_w = max(0, int(round((float(style.get("stroke", 6)) / 1080.0) * width)))
    glow_amt = float(style.get("glow", 0))
    shadow_on = bool(style.get("shadow", True))
    uppercase = bool(style.get("uppercase", True))
    text_color = _hex_to_rgba(style.get("text_color", "#FFFFFF"))
    active_color = _hex_to_rgba(style.get("active_color", "#B6FF2E"))
    bg_color = _hex_to_rgba(style.get("bg_color", "#111111"), 220)
    stroke_color = (0, 0, 0, 240)
    if template == "fire":
        active_color = (255, 107, 0, 255)
        text_color = (255, 243, 196, 255)
        glow_amt = max(glow_amt, 14.0)
    elif template == "ice":
        active_color = (56, 226, 255, 255)
        text_color = (232, 248, 255, 255)
        glow_amt = max(glow_amt, 14.0)
    elif template == "gold":
        active_color = (255, 208, 42, 255)
        text_color = (255, 255, 255, 255)
        glow_amt = max(glow_amt, 10.0)
    elif template == "neon" and glow_amt < 14:
        glow_amt = 16.0

    def _get_font(sz: int):
        sz = max(12, sz)
        key = (font_id, sz)
        if key not in font_cache:
            font_cache[key] = _resolve_font(font_id, sz)
        return font_cache[key]

    words = active_group["words"]
    active_idx = 0
    for idx, w in enumerate(words):
        if t >= float(w["start"]):
            active_idx = idx

    # Entry animation progress
    g_age = max(0.0, t - active_group["start"])
    enter_p = min(1.0, g_age / 0.22)
    alpha_mul = 1.0
    y_off = 0.0
    if anim == "fade":
        alpha_mul = enter_p
    elif anim == "bounce":
        y_off = (1.0 - _ease_out_back(enter_p)) * base_size * 0.65
    elif anim == "pop":
        alpha_mul = min(1.0, g_age / 0.1)

    # Netflix-style SDH pill badge for non-speech sound cues like [laughter], [gunshots], [music]
    if active_group.get("is_sfx"):
        sfx_txt = active_group["words"][0]["text"].strip()
        sfx_sz = max(18, int(base_size * 0.72))
        sfx_font = _get_font(sfx_sz)
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bb = draw.textbbox((0, 0), sfx_txt, font=sfx_font)
        tw = max(1, bb[2] - bb[0])
        th = max(sfx_sz, bb[3] - bb[1])
        pad_x = int(sfx_sz * 0.52)
        pad_y = int(sfx_sz * 0.26)
        cx = int(width * x_pct)
        cy = int(height * y_pct)
        rect = (cx - tw // 2 - pad_x, cy - th // 2 - pad_y, cx + tw // 2 + pad_x, cy + th // 2 + pad_y)
        draw.rounded_rectangle(rect, radius=int(sfx_sz * 0.45), fill=(12, 12, 16, 205), outline=(255, 255, 255, 90), width=2)
        draw.text((cx - tw // 2, cy - th // 2 - bb[1] // 3), sfx_txt, font=sfx_font, fill=(235, 240, 245, 245))
        return img

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    font = _get_font(base_size)
    space_w = int(base_size * 0.28)
    tokens = [
        (w["text"].upper() if uppercase else w["text"]).strip()
        for w in words
    ]

    # Measure layout (wrap softly if wider than 86% of frame)
    max_w = int(width * 0.86)
    lines: list[list[tuple[int, str, int, int]]] = []
    cur_line: list[tuple[int, str, int, int]] = []
    cur_w = 0
    for idx, tok in enumerate(tokens):
        if anim == "typewriter" and idx > active_idx:
            continue
        bb = draw.textbbox((0, 0), tok, font=font, stroke_width=stroke_w)
        tw = max(1, bb[2] - bb[0])
        th = max(base_size, bb[3] - bb[1])
        extra = space_w if cur_line else 0
        if template == "stairs":
            lines.append([(idx, tok, tw, th)])
            continue
        if cur_line and cur_w + extra + tw > max_w:
            lines.append(cur_line)
            cur_line = [(idx, tok, tw, th)]
            cur_w = tw
        else:
            cur_line.append((idx, tok, tw, th))
            cur_w += extra + tw
    if cur_line:
        lines.append(cur_line)
    if not lines:
        return None

    line_h = int(base_size * 1.24)
    total_h = line_h * len(lines)
    top_y = int(height * y_pct - total_h / 2 + y_off)

    glow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0)) if glow_amt > 0 else None
    glow_draw = ImageDraw.Draw(glow_layer) if glow_layer else None

    for l_idx, line in enumerate(lines):
        lw = sum(item[2] for item in line) + space_w * max(0, len(line) - 1)
        x = int(width * x_pct - lw / 2)
        if template == "stairs":
            shift = int((l_idx - (len(lines) - 1) / 2.0) * width * 0.08)
            x += shift
        y = top_y + l_idx * line_h
        if template == "scatter":
            x += int(math.sin(l_idx * 2.1 + active_group["start"]) * width * 0.04)
            y += int(math.cos(l_idx * 1.7 + active_group["start"]) * base_size * 0.25)

        for idx, tok, tw, th in line:
            is_active = idx == active_idx
            is_past = idx < active_idx
            w_obj = words[idx]
            w_age = max(0.0, t - float(w_obj["start"]))
            scale = 1.0
            if is_active and (template in ("punch", "boxpop") or anim in ("pop", "zoom")):
                scale = 1.0 + (0.18 if anim == "zoom" else 0.14) * (1.0 - min(1.0, w_age / 0.18))
            if is_active and template == "slide_glow":
                y_word_off = -int(base_size * 0.08 * (1.0 - min(1.0, w_age / 0.2)))
            else:
                y_word_off = 0

            w_font = _get_font(int(round(base_size * scale))) if abs(scale - 1.0) > 0.02 else font
            if template == "karaoke":
                color = active_color if (is_active or is_past) else (text_color[0], text_color[1], text_color[2], 140)
            else:
                color = active_color if is_active else text_color
            color = (color[0], color[1], color[2], int(color[3] * alpha_mul))
            sc = (stroke_color[0], stroke_color[1], stroke_color[2], int(stroke_color[3] * alpha_mul))

            if is_active and (highlight == "pill" or template == "boxpop"):
                pad_x = int(base_size * 0.22)
                pad_y = int(base_size * 0.10)
                rect = (x - pad_x, y + y_word_off - pad_y, x + tw + pad_x, y + y_word_off + base_size + pad_y)
                draw.rounded_rectangle(rect, radius=int(base_size * 0.24), fill=active_color)
                color = (12, 12, 16, int(255 * alpha_mul))
                sc = (0, 0, 0, 0)
            elif template == "clean":
                pad_x = int(base_size * 0.18)
                pad_y = int(base_size * 0.08)
                rect = (x - pad_x, y + y_word_off - pad_y, x + tw + pad_x, y + y_word_off + base_size + pad_y)
                draw.rounded_rectangle(rect, radius=int(base_size * 0.18), fill=bg_color)
                sc = (0, 0, 0, 0)

            if shadow_on and template not in ("clean", "neon"):
                off = max(2, int(base_size * 0.06))
                draw.text((x + off, y + y_word_off + off), tok, font=w_font, fill=(0, 0, 0, int(165 * alpha_mul)))

            if glow_draw is not None and (is_active or template in ("slide_glow", "neon", "fire", "ice", "gold")):
                gc = active_color if is_active else text_color
                glow_draw.text((x, y + y_word_off), tok, font=w_font, fill=(gc[0], gc[1], gc[2], 210))

            if is_active and highlight == "outline":
                draw.text(
                    (x, y + y_word_off),
                    tok,
                    font=w_font,
                    fill=(0, 0, 0, 0),
                    stroke_width=max(3, stroke_w),
                    stroke_fill=active_color,
                )
            else:
                draw.text(
                    (x, y + y_word_off),
                    tok,
                    font=w_font,
                    fill=color,
                    stroke_width=stroke_w if sc[3] > 0 else 0,
                    stroke_fill=sc,
                )

            if is_active and highlight == "underline":
                uh = max(4, int(base_size * 0.11))
                uy = y + y_word_off + int(base_size * 1.06)
                draw.rounded_rectangle((x, uy, x + tw, uy + uh), radius=uh // 2, fill=active_color)

            # Subtle Shine sweep bar over active word
            if is_active and highlight == "shine":
                sweep_p = (t * 2.1) % 1.4
                if 0.0 <= sweep_p <= 1.0:
                    sx = x + int((tw + 16) * sweep_p) - 8
                    draw.rectangle(
                        (sx, y + y_word_off, sx + max(6, int(base_size * 0.16)), y + y_word_off + base_size),
                        fill=(255, 255, 255, 95),
                    )
            x += tw + space_w

    if glow_layer is not None:
        blur_r = max(2, int(round(glow_amt * 0.6)))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=blur_r))
        img = Image.alpha_composite(glow_layer, img)

    return img


def _target_dimensions(aspect: str, resolution: str) -> tuple[int, int]:
    res_map = {"720p": 720, "1080p": 1080, "4k": 2160}
    short_side = res_map.get(resolution.lower(), 1080)
    if aspect == "16:9":
        w = int(round(short_side * 16 / 9))
        return (w if w % 2 == 0 else w + 1, short_side)
    if aspect == "1:1":
        return (short_side, short_side)
    # Default 9:16
    h = int(round(short_side * 16 / 9))
    return (short_side, h if h % 2 == 0 else h + 1)


def render_mp4(
    *,
    media_path: Path,
    out_path: Path,
    has_video: bool,
    duration: float,
    words: list[dict[str, Any]],
    cuts: list[dict[str, Any]],
    style: dict[str, Any],
    aspect: str = "9:16",
    resolution: str = "1080p",
    fps: int = 30,
    green_screen: bool = False,
    green_color: str = "#00FF00",
    enhance_opts: Optional[dict[str, Any]] = None,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> Path:
    if not FFMPEG_BIN:
        raise RuntimeError("ffmpeg is not available.")

    width, height = _target_dimensions(aspect, resolution)
    fps = 60 if int(fps) >= 60 else 30
    keeps = keep_segments_from_cuts(duration, cuts)

    # Remap caption words onto trimmed timeline
    trimmed_words: list[dict[str, Any]] = []
    for w in words:
        ns = remap_time(float(w["start"]), keeps)
        ne = remap_time(float(w["end"]), keeps)
        if ns is None or ne is None or ne <= ns:
            continue
        trimmed_words.append({**w, "start": ns, "end": ne})
    out_duration = max(0.2, sum(e - s for s, e in keeps))
    total_frames = max(1, int(math.ceil(out_duration * fps)))
    groups = build_caption_groups(trimmed_words, words_per_line=int(style.get("words_per_line", 3)))

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        base_video = td_path / "base.mp4"

        if on_progress:
            on_progress(5.0, "Preparing video & cuts…")

        use_solid_bg = green_screen or (not has_video)
        if use_solid_bg:
            bg_hex = green_color.strip().lstrip("#")
            if len(bg_hex) != 6:
                bg_hex = "00FF00"
            if len(keeps) == 1 and keeps[0][0] == 0.0 and abs(keeps[0][1] - duration) < 0.05:
                cmd = [
                    FFMPEG_BIN, "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=0x{bg_hex}:s={width}x{height}:r={fps}:d={out_duration:.3f}",
                    "-i", str(media_path),
                    "-shortest",
                    "-c:v", *fast_video_encode_args(width, height, high_quality=False)[1:],
                    "-c:a", "aac", "-b:a", "192k",
                    str(base_video),
                ]
            else:
                # Build audio concat from keep segments
                parts = []
                for idx, (s, e) in enumerate(keeps):
                    parts.append(f"[1:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS[a{idx}]")
                concat_in = "".join(f"[a{i}]" for i in range(len(keeps)))
                fc = ";".join(parts) + f";{concat_in}concat=n={len(keeps)}:v=0:a=1[aout]"
                cmd = [
                    FFMPEG_BIN, "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=0x{bg_hex}:s={width}x{height}:r={fps}:d={out_duration:.3f}",
                    "-i", str(media_path),
                    "-filter_complex", fc,
                    "-map", "0:v", "-map", "[aout]",
                    "-shortest",
                    "-c:v", *fast_video_encode_args(width, height, high_quality=False)[1:],
                    "-c:a", "aac", "-b:a", "192k",
                    str(base_video),
                ]
        else:
            # Video source: scale/crop to target aspect + optional enhance pipeline + apply keep segments
            if enhance_opts and enhance_opts.get("enabled"):
                from .enhancer import build_enhance_filter
                fit_filter = build_enhance_filter(enhance_opts, target_w=width, target_h=height, target_fps=fps)
            else:
                fit_filter = f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},fps={fps},format=yuv420p"
            if len(keeps) == 1 and keeps[0][0] == 0.0 and abs(keeps[0][1] - duration) < 0.05:
                cmd = [
                    FFMPEG_BIN, "-y", "-v", "error",
                    "-i", str(media_path),
                    "-vf", fit_filter,
                    *fast_video_encode_args(width, height, high_quality=False),
                    "-c:a", "aac", "-b:a", "192k",
                    str(base_video),
                ]
            else:
                v_parts = []
                a_parts = []
                for idx, (s, e) in enumerate(keeps):
                    v_parts.append(f"[0:v]trim={s:.3f}:{e:.3f},setpts=PTS-STARTPTS[v{idx}]")
                    a_parts.append(f"[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS[a{idx}]")
                vin = "".join(f"[v{i}][a{i}]" for i in range(len(keeps)))
                fc = ";".join(v_parts + a_parts) + f";{vin}concat=n={len(keeps)}:v=1:a=1[vc][ac];[vc]{fit_filter}[vout]"
                cmd = [
                    FFMPEG_BIN, "-y", "-v", "error",
                    "-i", str(media_path),
                    "-filter_complex", fc,
                    "-map", "[vout]", "-map", "[ac]",
                    *fast_video_encode_args(width, height, high_quality=False),
                    "-c:a", "aac", "-b:a", "192k",
                    str(base_video),
                ]

        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Base video prep failed: {res.stderr.strip()[:260]}")

        if on_progress:
            on_progress(25.0, "Rendering captions…")

        # Stream RGBA caption frames straight into hardware-accelerated ffmpeg overlay
        overlay_cmd = [
            FFMPEG_BIN, "-y", "-v", "error",
            "-i", str(base_video),
            "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
            "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=1,format=yuv420p",
            *fast_video_encode_args(width, height, high_quality=True),
            "-c:a", "copy",
            "-movflags", "+faststart",
            str(out_path),
        ]

        proc = subprocess.Popen(overlay_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        empty_frame = bytes(width * height * 4)
        font_cache: dict[tuple[str, int], Any] = {}
        last_cache_key: Any = None
        last_frame_bytes: bytes = empty_frame
        is_shine = style.get("highlight") == "shine"
        try:
            assert proc.stdin is not None
            for i in range(total_frames):
                t = i / fps
                # Fast cache: reuse identical rendered RGBA bytes across static frames (4-8x speedup!)
                g_idx = -1
                a_idx = -1
                anim_phase = -1
                for gi, g in enumerate(groups):
                    if g["start"] - 0.05 <= t <= g["end"] + 0.12:
                        g_idx = gi
                        for wi, w in enumerate(g["words"]):
                            if t >= float(w["start"]):
                                a_idx = wi
                        g_age = t - g["start"]
                        w_age = t - float(g["words"][max(0, a_idx)]["start"])
                        if is_shine:
                            anim_phase = i  # shine sweeps continuously
                        elif g_age < 0.25 or w_age < 0.22:
                            anim_phase = int(t * 30)  # smooth 30Hz animation update
                        else:
                            anim_phase = 99999  # completely static -> instant cached frame!
                        break
                cache_key = (g_idx, a_idx, anim_phase)
                if cache_key == last_cache_key:
                    frame_bytes = last_frame_bytes
                elif g_idx == -1:
                    frame_bytes = empty_frame
                    last_cache_key = cache_key
                    last_frame_bytes = empty_frame
                else:
                    frame_img = render_caption_frame(t, groups, width, height, style, font_cache)
                    frame_bytes = frame_img.tobytes() if frame_img is not None else empty_frame
                    last_cache_key = cache_key
                    last_frame_bytes = frame_bytes
                proc.stdin.write(frame_bytes)
                if on_progress and (i % max(1, fps) == 0 or i == total_frames - 1):
                    pct = 25.0 + 72.0 * ((i + 1) / total_frames)
                    on_progress(min(97.0, pct), f"Rendering {int(pct)}%")
            proc.stdin.close()
            stderr_out = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="ignore")
            rc = proc.wait()
            if rc != 0:
                raise RuntimeError(f"Export failed: {stderr_out.strip()[:260]}")
        except Exception:
            proc.kill()
            raise

    if on_progress:
        on_progress(100.0, "Done")
    return out_path
