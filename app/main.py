from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .autotrim import run_autotrim
from .config import (
    EXPORTS_DIR,
    FFMPEG_BIN,
    FFPROBE_BIN,
    FONT_EXTS,
    FONTS_DIR,
    MEDIA_EXTS,
    PROJECTS_DIR,
    STATIC_DIR,
    SUPPORTED_LANGUAGES,
    UPLOADS_DIR,
    list_custom_fonts,
    probe_media,
)
from .renderer import export_srt, render_mp4
from .enhancer import enhance_video_file
from .transcriber import available_engines, parse_srt_or_vtt, transcribe_media

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    global _loop
    _loop = asyncio.get_running_loop()
    yield


app = FastAPI(title="Caption-da", version="1.0.0", lifespan=_lifespan)

_raw_origins = os.environ.get("ALLOWED_ORIGINS", "*").strip()
_allowed_origins = (
    ["*"]
    if not _raw_origins or _raw_origins == "*"
    else [o.strip().rstrip("/") for o in _raw_origins.split(",") if o.strip()]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

MEDIA_DB_FILE = PROJECTS_DIR / "media.json"
SESSION_FILE = PROJECTS_DIR / "session.json"
PROJECTS_DB_FILE = PROJECTS_DIR / "projects.json"

_media_store: dict[str, dict[str, Any]] = {}
_projects_store: dict[str, dict[str, Any]] = {}
_active_project_id: Optional[str] = None
_export_jobs: dict[str, dict[str, Any]] = {}
_export_subs: dict[str, list[asyncio.Queue[str]]] = {}
_lock = threading.RLock()
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="caption-da")
_loop: Optional[asyncio.AbstractEventLoop] = None


def _load_media_db() -> None:
    if not MEDIA_DB_FILE.is_file():
        return
    try:
        raw = json.loads(MEDIA_DB_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for mid, rec in raw.items():
                if isinstance(rec, dict) and rec.get("path") and Path(rec["path"]).is_file():
                    _media_store[mid] = rec
    except Exception:
        pass


def _save_media_db() -> None:
    with _lock:
        data = dict(_media_store)
    tmp = MEDIA_DB_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(MEDIA_DB_FILE)
    except Exception:
        pass


def _public_media(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in rec.items() if k != "path"}


def _save_projects_db() -> None:
    with _lock:
        payload = {"active_id": _active_project_id, "items": _projects_store}
    tmp = PROJECTS_DB_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(PROJECTS_DB_FILE)
    except Exception:
        pass


def _load_projects_db() -> None:
    global _active_project_id
    if PROJECTS_DB_FILE.is_file():
        try:
            raw = json.loads(PROJECTS_DB_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                _active_project_id = raw.get("active_id")
                items = raw.get("items") or {}
                for pid, p in items.items():
                    mid = p.get("media_id")
                    if mid in _media_store and Path(_media_store[mid]["path"]).is_file():
                        _projects_store[pid] = p
        except Exception:
            pass
    # One-time migration from legacy session.json so existing work is never lost
    if not _projects_store and SESSION_FILE.is_file():
        try:
            sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            mid = sess.get("media_id")
            if mid and mid in _media_store:
                pid = uuid.uuid4().hex[:10]
                _projects_store[pid] = {
                    **sess,
                    "id": pid,
                    "name": _media_store[mid].get("name", "Project"),
                    "updated_at": time.time(),
                }
                _active_project_id = pid
                _save_projects_db()
        except Exception:
            pass


def _project_summary(p: dict[str, Any]) -> dict[str, Any]:
    mid = p.get("media_id")
    rec = _media_store.get(mid) if mid else None
    return {
        "id": p["id"],
        "name": p.get("name") or (rec.get("name") if rec else "Project"),
        "media_id": mid,
        "duration": float(rec.get("duration") or 0.0) if rec else 0.0,
        "aspect": p.get("aspect", "9:16"),
        "words_count": len(p.get("words") or []),
        "cuts_count": len([c for c in (p.get("cuts") or []) if c.get("enabled", True)]),
        "updated_at": float(p.get("updated_at") or 0.0),
        "active": p["id"] == _active_project_id,
    }


_load_media_db()
_load_projects_db()


def _emit_export(job_id: str, payload: dict[str, Any]) -> None:
    msg = json.dumps(payload, ensure_ascii=False)
    loop = _loop
    if not loop or loop.is_closed():
        return
    with _lock:
        queues = list(_export_subs.get(job_id, []))
    for q in queues:
        def _put(queue: asyncio.Queue[str] = q, data: str = msg) -> None:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                pass
        loop.call_soon_threadsafe(_put)


MAX_UPLOAD_MB = max(10, int(os.environ.get("MAX_UPLOAD_MB", "250")))
_JOB_TTL_SEC = 3600.0


def _prune_old_jobs() -> None:
    now = time.time()
    with _lock:
        stale = [
            jid for jid, j in _export_jobs.items()
            if j.get("status") in ("done", "error") and (now - float(j.get("created_at") or now)) > _JOB_TTL_SEC
        ]
        for jid in stale:
            _export_jobs.pop(jid, None)
            _export_subs.pop(jid, None)


def _compute_waveform_peaks(media_path: Path, buckets: int = 180) -> list[float]:
    if not FFMPEG_BIN:
        return [0.25] * buckets
    cmd = [
        FFMPEG_BIN, "-nostdin", "-v", "error",
        "-i", str(media_path),
        "-vn", "-ac", "1", "-ar", "2000",
        "-f", "s16le", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=60)
    raw = res.stdout or b""
    total_samples = len(raw) // 2
    if total_samples < buckets:
        return [0.2] * buckets
    step = total_samples // buckets
    peaks: list[float] = []
    max_val = 1
    for i in range(buckets):
        start_b = i * step * 2
        end_b = min(len(raw), start_b + step * 2)
        chunk = raw[start_b:end_b]
        # Sample evenly inside bucket for blazing speed
        stride = max(2, (len(chunk) // 64) & ~1)
        p = 0
        for pos in range(0, len(chunk) - 1, stride):
            v = abs(int.from_bytes(chunk[pos:pos + 2], "little", signed=True))
            if v > p:
                p = v
        peaks.append(float(p))
        if p > max_val:
            max_val = p
    return [round(min(1.0, max(0.06, v / max_val)), 3) for v in peaks]


class TranscribeRequest(BaseModel):
    media_id: str
    language: str = "auto"
    model_size: Optional[str] = None
    two_pass: bool = True


class ImportSrtRequest(BaseModel):
    text: str = Field(..., min_length=1)


class AutoTrimRequest(BaseModel):
    media_id: str
    style: str = "natural"
    words: list[dict[str, Any]] = Field(default_factory=list)


class ExportSrtRequest(BaseModel):
    media_id: str
    words: list[dict[str, Any]] = Field(default_factory=list)
    words_per_line: int = 5
    cuts: list[dict[str, Any]] = Field(default_factory=list)


class EnhanceRequest(BaseModel):
    media_id: str
    clarity: float = 0.55
    denoise: float = 0.35
    contrast: float = 1.08
    saturation: float = 1.12
    brightness: float = 0.02
    smooth: bool = False
    upscale_4k: bool = False


class ExportMp4Request(BaseModel):
    media_id: str
    words: list[dict[str, Any]] = Field(default_factory=list)
    cuts: list[dict[str, Any]] = Field(default_factory=list)
    style: dict[str, Any] = Field(default_factory=dict)
    aspect: str = "9:16"
    resolution: str = "1080p"
    fps: int = 30
    green_screen: bool = False
    green_color: str = "#00FF00"
    enhance: Optional[dict[str, Any]] = None


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "ffmpeg": bool(FFMPEG_BIN),
        "ffprobe": bool(FFPROBE_BIN),
        "engines": available_engines(),
    }


@app.get("/api/meta")
def meta():
    return {
        "languages": SUPPORTED_LANGUAGES,
        "fonts": list_custom_fonts(),
        "engines": available_engines(),
    }


@app.post("/api/upload")
async def upload_media(file: UploadFile = File(...)):
    orig_name = file.filename or "media.mp4"
    ext = Path(orig_name).suffix.lower()
    if ext not in MEDIA_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")

    media_id = uuid.uuid4().hex[:12]
    dest = UPLOADS_DIR / f"{media_id}{ext}"
    size = 0
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    with dest.open("wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail=f"File exceeds {MAX_UPLOAD_MB} MB limit.")
            out.write(chunk)

    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        info = await asyncio.to_thread(probe_media, dest)
        peaks = await asyncio.to_thread(_compute_waveform_peaks, dest) if info["has_audio"] else [0.15] * 180
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record = {
        "id": media_id,
        "name": orig_name,
        "path": str(dest),
        "url": f"/api/media/{media_id}",
        "size": size,
        "waveform": peaks,
        **info,
    }
    with _lock:
        _media_store[media_id] = record
    _save_media_db()
    return _public_media(record)


@app.get("/api/projects")
def list_projects():
    with _lock:
        items = [_project_summary(p) for p in _projects_store.values()]
    items.sort(key=lambda x: x["updated_at"], reverse=True)
    return {"projects": items, "active_id": _active_project_id}


@app.post("/api/projects")
async def create_project(request: Request):
    global _active_project_id
    payload = await request.json()
    mid = payload.get("media_id")
    with _lock:
        rec = _media_store.get(mid) if mid else None
    if not rec:
        raise HTTPException(status_code=404, detail="Media not found.")
    pid = uuid.uuid4().hex[:10]
    proj = {
        "id": pid,
        "name": payload.get("name") or rec.get("name") or "Project",
        "media_id": mid,
        "aspect": payload.get("aspect") or ("16:9" if rec.get("width", 0) > rec.get("height", 0) else "9:16"),
        "words": payload.get("words") or [],
        "cuts": payload.get("cuts") or [],
        "style": payload.get("style") or {},
        "enhance": payload.get("enhance") or {},
        "trimStyle": payload.get("trimStyle") or "natural",
        "activeTab": payload.get("activeTab") or "captions",
        "language": payload.get("language") or "tanglish",
        "page": payload.get("page") or "edit",
        "currentTime": float(payload.get("currentTime") or 0.0),
        "updated_at": time.time(),
    }
    with _lock:
        _projects_store[pid] = proj
        _active_project_id = pid
    _save_projects_db()
    return {"project": proj, "summary": _project_summary(proj), "media": _public_media(rec)}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    global _active_project_id
    with _lock:
        proj = _projects_store.get(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        rec = _media_store.get(proj.get("media_id") or "")
        if not rec or not Path(rec["path"]).is_file():
            raise HTTPException(status_code=404, detail="Project media missing.")
        _active_project_id = project_id
    _save_projects_db()
    return {"project": proj, "media": _public_media(rec)}


@app.put("/api/projects/{project_id}")
async def update_project(project_id: str, request: Request):
    global _active_project_id
    payload = await request.json()
    with _lock:
        proj = _projects_store.get(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        for k in ("name", "aspect", "words", "cuts", "style", "enhance", "trimStyle", "activeTab", "language", "page", "currentTime"):
            if k in payload:
                proj[k] = payload[k]
        proj["updated_at"] = time.time()
        _active_project_id = project_id
    _save_projects_db()
    return {"ok": True, "summary": _project_summary(proj)}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    global _active_project_id
    orphan_media: Optional[str] = None
    with _lock:
        proj = _projects_store.pop(project_id, None)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        mid = proj.get("media_id")
        if mid and not any(p.get("media_id") == mid for p in _projects_store.values()):
            orphan_media = mid
        if _active_project_id == project_id:
            _active_project_id = next(iter(_projects_store.keys()), None)

    if orphan_media:
        with _lock:
            rec = _media_store.pop(orphan_media, None)
        if rec and rec.get("path"):
            Path(rec["path"]).unlink(missing_ok=True)
        (PROJECTS_DIR / f"{orphan_media}.srt").unlink(missing_ok=True)
        _save_media_db()

    _save_projects_db()
    return {"ok": True, "active_id": _active_project_id}


@app.get("/api/session")
def get_session():
    with _lock:
        if _active_project_id and _active_project_id in _projects_store:
            proj = _projects_store[_active_project_id]
            rec = _media_store.get(proj.get("media_id") or "")
            if rec and Path(rec["path"]).is_file():
                return {"session": proj, "media": _public_media(rec)}
    return {"session": None, "media": None}


@app.put("/api/session")
async def save_session(request: Request):
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Session must be an object.")
    tmp = SESSION_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(SESSION_FILE)
    return {"ok": True}


@app.delete("/api/session")
def clear_session():
    SESSION_FILE.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/media/{media_id}")
def serve_media(media_id: str):
    with _lock:
        rec = _media_store.get(media_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Media not found.")
    path = Path(rec["path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Media file missing.")
    return FileResponse(str(path), filename=rec["name"])


@app.post("/api/transcribe")
async def transcribe(req: TranscribeRequest):
    with _lock:
        rec = _media_store.get(req.media_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Media not found.")
    try:
        result = await asyncio.to_thread(
            transcribe_media,
            Path(rec["path"]),
            req.language,
            req.model_size,
            req.two_pass,
        )
        # Auto-write synced .srt file right next to the project metadata
        words = result.get("words") or []
        srt_text = export_srt(words, words_per_line=4, duration=float(rec.get("duration") or 0.0))
        srt_path = PROJECTS_DIR / f"{req.media_id}.srt"
        srt_path.write_text(srt_text, encoding="utf-8")
        result["srt_url"] = f"/api/media/{req.media_id}/srt"
        result["srt_text"] = srt_text
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/media/{media_id}/srt")
def download_media_srt(media_id: str):
    safe_id = Path(media_id).name
    srt_path = PROJECTS_DIR / f"{safe_id}.srt"
    if not srt_path.is_file():
        raise HTTPException(status_code=404, detail="SRT not generated yet.")
    return FileResponse(
        str(srt_path),
        filename=f"caption-da_{safe_id}.srt",
        media_type="application/x-subrip",
    )


@app.post("/api/import-srt")
def import_srt(req: ImportSrtRequest):
    words = parse_srt_or_vtt(req.text)
    if not words:
        raise HTTPException(status_code=400, detail="No valid captions found in file.")
    return {"words": words}


@app.post("/api/autotrim")
async def autotrim(req: AutoTrimRequest):
    with _lock:
        rec = _media_store.get(req.media_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Media not found.")
    cuts = await asyncio.to_thread(
        run_autotrim,
        Path(rec["path"]),
        float(rec.get("duration") or 0.0),
        req.words,
        req.style,
    )
    return {"cuts": cuts}


@app.post("/api/fonts/upload")
async def upload_font(file: UploadFile = File(...)):
    orig = file.filename or "font.ttf"
    ext = Path(orig).suffix.lower()
    if ext not in FONT_EXTS:
        raise HTTPException(status_code=400, detail="Upload a .ttf or .otf font file.")
    safe_stem = "".join(c for c in Path(orig).stem if c.isalnum() or c in "-_ ")[:40].strip() or "CustomFont"
    dest = FONTS_DIR / f"{safe_stem.replace(' ', '_')}{ext}"
    content = await file.read(15 * 1024 * 1024 + 1)
    if not content or len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Invalid font file size (max 15 MB).")
    dest.write_bytes(content)
    return {"font": {"id": dest.name, "label": safe_stem, "url": f"/fonts/{dest.name}"}}


@app.post("/api/export/srt")
def export_srt_endpoint(req: ExportSrtRequest):
    with _lock:
        rec = _media_store.get(req.media_id)
    duration = float(rec.get("duration") or 0.0) if rec else 0.0
    srt = export_srt(req.words, words_per_line=req.words_per_line, cuts=req.cuts, duration=duration)
    return PlainTextResponse(
        content=srt,
        media_type="application/x-subrip",
        headers={"Content-Disposition": 'attachment; filename="caption-da.srt"'},
    )


@app.post("/api/enhance")
def start_enhance(req: EnhanceRequest):
    with _lock:
        rec = _media_store.get(req.media_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Media not found.")
    if not rec.get("has_video", True):
        raise HTTPException(status_code=400, detail="Enhance requires a video file.")

    _prune_old_jobs()
    job_id = f"enh_{uuid.uuid4().hex[:8]}"
    out_file = EXPORTS_DIR / f"caption-da_{job_id}.mp4"
    job = {"id": job_id, "status": "rendering", "progress": 0.0, "phase": "Queued…", "error": None, "url": None, "created_at": time.time()}
    with _lock:
        _export_jobs[job_id] = job

    def _run() -> None:
        def _prog(pct: float, phase: str) -> None:
            with _lock:
                j = _export_jobs.get(job_id)
                if j:
                    j["progress"] = round(pct, 1)
                    j["phase"] = phase
            _emit_export(job_id, {"id": job_id, "status": "rendering", "progress": round(pct, 1), "phase": phase})

        try:
            enhance_video_file(
                src_path=Path(rec["path"]),
                out_path=out_file,
                opts=req.model_dump(),
                duration=float(rec.get("duration") or 0.0),
                on_progress=_prog,
            )
            dl_url = f"/api/export/{job_id}/file"
            with _lock:
                _export_jobs[job_id].update({"status": "done", "progress": 100.0, "phase": "Ready", "url": dl_url})
            _emit_export(job_id, {"id": job_id, "status": "done", "progress": 100.0, "phase": "Ready", "url": dl_url})
        except Exception as exc:
            with _lock:
                _export_jobs[job_id].update({"status": "error", "error": str(exc), "phase": "Failed"})
            _emit_export(job_id, {"id": job_id, "status": "error", "error": str(exc), "phase": "Failed"})

    _executor.submit(_run)
    return {"job": job}


@app.post("/api/export/mp4")
def start_export_mp4(req: ExportMp4Request):
    with _lock:
        rec = _media_store.get(req.media_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Media not found.")

    _prune_old_jobs()
    job_id = uuid.uuid4().hex[:10]
    out_file = EXPORTS_DIR / f"caption-da_{job_id}.mp4"
    job = {"id": job_id, "status": "rendering", "progress": 0.0, "phase": "Queued…", "error": None, "url": None, "created_at": time.time()}
    with _lock:
        _export_jobs[job_id] = job

    def _run() -> None:
        def _prog(pct: float, phase: str) -> None:
            with _lock:
                j = _export_jobs.get(job_id)
                if j:
                    j["progress"] = round(pct, 1)
                    j["phase"] = phase
            _emit_export(job_id, {"id": job_id, "status": "rendering", "progress": round(pct, 1), "phase": phase})

        try:
            render_mp4(
                media_path=Path(rec["path"]),
                out_path=out_file,
                has_video=bool(rec.get("has_video", True)),
                has_audio=bool(rec.get("has_audio", True)),
                duration=float(rec.get("duration") or 0.0),
                words=req.words,
                cuts=req.cuts,
                style=req.style,
                aspect=req.aspect,
                resolution=req.resolution,
                fps=req.fps,
                green_screen=req.green_screen,
                green_color=req.green_color,
                enhance_opts=req.enhance,
                on_progress=_prog,
            )
            dl_url = f"/api/export/{job_id}/file"
            with _lock:
                _export_jobs[job_id].update({"status": "done", "progress": 100.0, "phase": "Ready", "url": dl_url})
            _emit_export(job_id, {"id": job_id, "status": "done", "progress": 100.0, "phase": "Ready", "url": dl_url})
        except Exception as exc:
            with _lock:
                _export_jobs[job_id].update({"status": "error", "error": str(exc), "phase": "Failed"})
            _emit_export(job_id, {"id": job_id, "status": "error", "error": str(exc), "phase": "Failed"})

    _executor.submit(_run)
    return {"job": job}


@app.get("/api/export/{job_id}")
def get_export_status(job_id: str):
    with _lock:
        job = _export_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.get("/api/export/{job_id}/events")
async def export_events(job_id: str, request: Request):
    q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
    with _lock:
        _export_subs.setdefault(job_id, []).append(q)
        current = dict(_export_jobs.get(job_id, {}))

    async def stream():
        try:
            if current:
                yield f"data: {json.dumps(current, ensure_ascii=False)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {msg}\n\n"
                    data = json.loads(msg)
                    if data.get("status") in ("done", "error"):
                        break
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            with _lock:
                if job_id in _export_subs and q in _export_subs[job_id]:
                    _export_subs[job_id].remove(q)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/export/{job_id}/file")
def download_export(job_id: str):
    safe_id = Path(job_id).name
    out_file = EXPORTS_DIR / f"caption-da_{safe_id}.mp4"
    if not out_file.is_file():
        raise HTTPException(status_code=404, detail="Export file not found.")
    return FileResponse(str(out_file), filename="caption-da.mp4", media_type="video/mp4")


app.mount("/fonts", StaticFiles(directory=str(FONTS_DIR)), name="fonts")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))
