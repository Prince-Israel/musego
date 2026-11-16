"""Musego API + static site. Run:  uvicorn app:app --port 8000  (from ./server)"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import traceback
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from typing import List, Optional
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from starlette.background import BackgroundTask
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import hashlib

import accounts
import admin as admin_mod
import clone as clone_mod
import db
import dsp
import payments
import pricing
import separate as sep
import support
import seo

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = Path(os.environ.get("MUSEGO_DATA", ROOT / "server" / "data"))
DATA.mkdir(parents=True, exist_ok=True)
TTL = 60 * 60
ALLOWED = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".aif", ".aiff", ".mp4", ".mov", ".webm", ".wma", ".opus",
           ".amr", ".mkv", ".avi", ".flv", ".3gp", ".wmv", ".m4v", ".mpeg", ".mpg", ".ts", ".caf", ".ac3", ".mp2", ".oga", ".weba"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".flv", ".3gp", ".wmv", ".m4v", ".mpeg", ".mpg", ".ts"}
TOOLS = {"stems", "clean", "dereverb", "master", "clone", "convert", "compress"}
# Free tools (everything except the stem splitter) are never stored: no database row, files removed as soon as they are
# downloaded, on refresh/leaving the page, on logout, or after EPHEMERAL_MINUTES if the browser vanished.
EPHEMERAL = {"clean", "dereverb", "master", "convert", "compress"}
EPHEMERAL_MINUTES = int(os.environ.get("MUSEGO_EPHEMERAL_MINUTES", "60"))
STEM_TTL_DAYS = 3                                    # paid plans: results are removed this long after the last download
STALE_DAYS = int(os.environ.get("MUSEGO_ORIGINAL_DAYS", "30"))   # paid plans: originals (and any undownloaded results) are kept this long
FREE_SAFETY_HOURS = int(os.environ.get("MUSEGO_FREE_SAFETY_HOURS", "24"))   # free/guest: safety net if they never download or log out
CONVERT_PER_HOUR = int(os.environ.get("MUSEGO_CONVERT_PER_HOUR", "40"))
_conv_hits: dict = {}

app = FastAPI(title="Musego", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=800)
db.init()
db.x("UPDATE jobs SET status='error', message='Interrupted by a server restart. Press Regenerate (free) to run it again.' WHERE status='running'")
pricing.start_refresh_loop()
app.include_router(accounts.router)
app.include_router(payments.router)
app.include_router(support.router)
app.include_router(admin_mod.router)
pool = ThreadPoolExecutor(max_workers=int(os.environ.get("MUSEGO_WORKERS", "2")))
jobs: dict[str, dict] = {}
lock = threading.Lock()


def _jdump(v):
    return json.dumps(v if v is not None else [])


def _persist(jid):
    j = jobs.get(jid)
    if not j or j.get("ephemeral"):
        return
    db.x("UPDATE jobs SET status=?, results=?, notes=?, meta=?, message=? WHERE id=?",
         (j["status"], _jdump(j.get("results")), _jdump(j.get("notes")), json.dumps(j.get("meta") or {}), j.get("message", ""), jid))


def _row_to_job(r) -> dict:
    da = r["downloaded_at"]
    return {"id": r["id"], "tool": r["tool"], "status": r["status"], "progress": 1.0 if r["status"] == "done" else 0.0,
            "message": r["message"] or "", "results": json.loads(r["results"] or "[]"), "notes": json.loads(r["notes"] or "[]"),
            "meta": json.loads(r["meta"] or "{}"), "original_name": r["original_name"], "stems_deleted": bool(r["stems_deleted"]),
            "downloaded_at": da, "delete_at": (da + STEM_TTL_DAYS * 86400) if da and not r["stems_deleted"] else None,
            "created": r["created"], "seconds": r["seconds"]}


def get_job(jid):
    live = jobs.get(jid)
    if live and live.get("ephemeral"):
        base = {"id": jid, "tool": live["tool"], "status": live["status"], "progress": live["progress"], "message": live["message"],
                "results": live["results"], "notes": live["notes"], "meta": live["meta"], "original_name": live.get("name", ""),
                "stems_deleted": False, "downloaded_at": None, "delete_at": None, "created": live["created"], "seconds": 0}
        return base, {"owner": live["owner"], "status": live["status"], "ephemeral": True}
    r = db.q("SELECT * FROM jobs WHERE id=?", (jid,), one=True)
    if not r:
        return None
    base = _row_to_job(r)
    live = jobs.get(jid)
    if live and r["status"] == "running":
        base.update(status=live["status"], progress=live["progress"], message=live["message"])
    return base, r


def _check_access(request: Request, row):
    u = accounts.current_user(request)
    if u and u["role"] == "admin":
        return
    if row["owner"] != accounts.owner_of(request, u):
        raise HTTPException(404, "Job not found")


def purge_outputs(jid, keep_sources=True):
    """Delete generated files for a job; the uploaded original(s) and reference stay."""
    folder = DATA / jid
    if not folder.is_dir():
        return
    for f in folder.iterdir():
        if keep_sources and f.is_file() and (f.stem.startswith("source") or f.stem.startswith("reference")):
            continue
        if f.is_dir():
            shutil.rmtree(f, ignore_errors=True)
        else:
            try: f.unlink()
            except OSError: pass


def owner_is_free(owner: str, _cache: Optional[dict] = None) -> bool:
    """Guests and free accounts get the strict "delete after download / logout" retention."""
    if not owner.startswith("u:"):
        return True
    if _cache is not None and owner in _cache:
        return _cache[owner]
    u = db.q("SELECT * FROM users WHERE id=?", (owner[2:],), one=True)
    free = (not u) or accounts.effective_plan(u) == "free"
    if _cache is not None:
        _cache[owner] = free
    return free


def drop_job(jid):
    """Remove a job completely: every file, the original too, and its library entry."""
    shutil.rmtree(DATA / jid, ignore_errors=True)
    db.x("DELETE FROM jobs WHERE id=?", (jid,))
    jobs.pop(jid, None)


def purge_owner(owner: str):
    for r in db.q("SELECT id FROM jobs WHERE owner=? AND status!='running'", (owner,)):
        drop_job(r["id"])


def cleanup_once():
    now = int(time.time())
    cache: dict = {}
    n = 0
    for jid, j in list(jobs.items()):                       # free-tool jobs whose browser never came back
        if j.get("ephemeral") and j["status"] != "running" and time.time() - j["created"] > EPHEMERAL_MINUTES * 60:
            drop_job(jid); n += 1
    for r in db.q("SELECT id FROM jobs WHERE tool IN (%s) AND status!='running'" % ",".join("?" * len(EPHEMERAL)), tuple(EPHEMERAL)):
        drop_job(r["id"]); n += 1                           # free tools are no longer stored: remove any older records
    # 1) paid plans: results go 3 days after the last download; originals + everything else after 1 month
    for r in db.q("SELECT id, owner, results, created, downloaded_at, stems_deleted FROM jobs WHERE status!='running'"):
        free = owner_is_free(r["owner"], cache)
        if free:
            if r["created"] < now - FREE_SAFETY_HOURS * 3600:
                drop_job(r["id"]); n += 1
            continue
        if r["created"] < now - STALE_DAYS * 86400:
            drop_job(r["id"]); n += 1
        elif not r["stems_deleted"] and r["downloaded_at"] and r["downloaded_at"] < now - STEM_TTL_DAYS * 86400:
            purge_outputs(r["id"])
            keep = [x for x in json.loads(r["results"] or "[]") if x.get("key") == "original"]
            db.x("UPDATE jobs SET stems_deleted=1, results=?, message='Generated files were removed. Regenerate for free.' WHERE id=?",
                 (json.dumps(keep), r["id"]))
            jobs.pop(r["id"], None); n += 1
    return n


def _on_logout(u):
    for jid, j in list(jobs.items()):
        if j.get("ephemeral") and j["owner"] == f"u:{u['id']}":
            drop_job(jid)
    if accounts.effective_plan(u) == "free" and u["role"] != "admin":
        purge_owner(f"u:{u['id']}")


accounts.LOGOUT_HOOKS.append(_on_logout)


def _cleanup_loop():
    while True:
        try:
            cleanup_once()
        except Exception:
            traceback.print_exc()
        time.sleep(3600)


threading.Thread(target=_cleanup_loop, daemon=True).start()


def _set(jid, **kw):
    with lock:
        jobs.setdefault(jid, {}).update(kw)


def _progress(jid):
    def f(p, msg=None):
        _set(jid, progress=round(min(0.99, p), 3), **({"message": msg} if msg else {}))
    return f


def _result(jid, key, label, path):
    return {"key": key, "label": label, "url": f"/files/{jid}/{Path(path).name}", "name": Path(path).name}


CODECS = {   # target -> (extension, ffmpeg args, lossy?)
    "mp3": ("mp3", ["-c:a", "libmp3lame"], True), "wav": ("wav", ["-c:a", "pcm_s16le"], False),
    "flac": ("flac", ["-c:a", "flac"], False), "m4a": ("m4a", ["-c:a", "aac"], True), "aac": ("aac", ["-c:a", "aac", "-f", "adts"], True),
    "ogg": ("ogg", ["-c:a", "libvorbis"], True), "opus": ("opus", ["-c:a", "libopus"], True),
    "aiff": ("aiff", ["-c:a", "pcm_s16be"], False), "wma": ("wma", ["-c:a", "wmav2"], True), "alac": ("m4a", ["-c:a", "alac"], False),
}


def convert_file(src, out, opts, prog, display_name):
    """Any audio/video -> the chosen audio format with ffmpeg (no resampling unless asked)."""
    import re
    import subprocess
    if not dsp.HAVE_FFMPEG:
        raise RuntimeError("Conversion needs ffmpeg on the server.")
    target = opts.get("target", "mp3")
    if target not in CODECS:
        raise RuntimeError("Unsupported output format")
    ext, args, lossy = CODECS[target]
    args = list(args)
    if target == "wav" and str(opts.get("bit_depth", "16")) == "24":
        args = ["-c:a", "pcm_s24le"]
    if lossy:
        br = int(opts.get("bitrate", 320))
        args += ["-b:a", f"{max(32, min(br, 320))}k"]
    if opts.get("sample_rate") and str(opts["sample_rate"]).isdigit():
        args += ["-ar", str(int(opts["sample_rate"]))]
    if opts.get("mono"):
        args += ["-ac", "1"]
    stem = re.sub(r"[^\w\-. ]+", "", Path(display_name).stem).strip()[:80] or "audio"
    dest = Path(out) / f"{stem}.{ext}"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-i", src, "-vn", "-map_metadata", "0", *args, str(dest)]
    prog(0.05, "Converting")
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, bufsize=1)
    total, tail = 0.0, []
    for line in proc.stderr:
        tail.append(line); tail = tail[-12:]
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", line)
        if m: total = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        m = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
        if m and total:
            prog(0.05 + 0.9 * min(1, (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])) / total), "Converting")
    if proc.wait() != 0 or not dest.exists():
        raise RuntimeError("Couldn't convert this file. It may be damaged, DRM-protected, or have no audio track.")
    return str(dest), {"engine": "ffmpeg", "output_mb": round(dest.stat().st_size / 1048576, 2)}


def compress_file(src, out, opts, prog, display_name):
    """Visually lossless compression. Images are re-encoded with optimised settings (PNG stays lossless), videos with
    H.264 at a quality level the eye can't tell from the source. Resolution and frame rate are untouched."""
    import re
    import subprocess
    ext = Path(src).suffix.lower()
    level = opts.get("level") if opts.get("level") in ("light", "balanced", "strong", "max") else "balanced"
    strong = level in ("strong", "max")
    jq = {"light": [90, 86], "balanced": [82, 78], "strong": [72, 66], "max": [60, 52]}[level]
    crf = {"light": "20", "balanced": "24", "strong": "28", "max": "32"}[level]
    orig = os.path.getsize(src)
    stem = re.sub(r"[^\w\-. ]+", "", Path(display_name).stem).strip()[:80] or "file"
    note = None
    if ext in IMAGE_EXT:
        from PIL import Image, ImageOps
        prog(0.1, "Optimising the image")
        im = Image.open(src)
        im.load()
        icc = im.info.get("icc_profile")
        sub = -1
        if im.format == "JPEG":
            from PIL import JpegImagePlugin
            sub = JpegImagePlugin.get_sampling(im)      # keep the source's chroma subsampling: no extra colour loss
        if ext in (".jpg", ".jpeg", ".webp", ".png", ".gif"):
            im = ImageOps.exif_transpose(im)
        if ext in (".jpg", ".jpeg"):
            dest = Path(out) / f"{stem}-compressed.jpg"
            rgb = im.convert("RGB")
            for q in jq:
                kw = dict(quality=q, optimize=True, progressive=True)
                if icc:
                    kw["icc_profile"] = icc
                if sub >= 0:
                    kw["subsampling"] = sub
                rgb.save(dest, "JPEG", **kw)
                if dest.stat().st_size < orig:
                    break
        elif ext == ".webp":
            dest = Path(out) / f"{stem}-compressed.webp"
            for q in jq:
                im.save(dest, "WEBP", quality=q, method=6)
                if dest.stat().st_size < orig:
                    break
        elif ext == ".gif":
            dest = Path(out) / f"{stem}-compressed.gif"
            im.save(dest, "GIF", optimize=True, save_all=True)
        else:                                     # PNG, BMP, TIFF -> optimised PNG (lossless unless "Smaller")
            dest = Path(out) / f"{stem}-compressed.png"
            pal = im
            if im.mode in ("RGB", "L") and im.getcolors(256):           # few colours: a palette is exactly lossless
                pal = im.convert("P", palette=Image.ADAPTIVE, colors=256)
            elif strong and im.mode in ("RGB", "RGBA"):
                pal = im.quantize(256, method=Image.FASTOCTREE if im.mode == "RGBA" else Image.MEDIANCUT)
            kw = {"icc_profile": icc} if icc and pal.mode != "P" else {}
            pal.save(dest, "PNG", optimize=True, compress_level=9, **kw)
        prog(0.9, "Checking the result")
    elif ext in VIDEO_EXT:
        if not dsp.HAVE_FFMPEG:
            raise RuntimeError("Video compression needs ffmpeg on the server.")
        dest = Path(out) / f"{stem}-compressed.mp4"
        cmd = ["ffmpeg", "-y", "-hide_banner", "-i", src, "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264",
               "-crf", crf, "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
               "-movflags", "+faststart", "-map_metadata", "-1", str(dest)]
        prog(0.03, "Compressing the video")
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, bufsize=1)
        total = 0.0
        for line in proc.stderr:
            m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", line)
            if m:
                total = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
            m = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
            if m and total:
                done = min(1, (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])) / total)
                prog(0.03 + 0.92 * done, f"Compressing the video: {int(done * 100)}%")
        if proc.wait() != 0 or not dest.exists():
            raise RuntimeError("Couldn't compress this video. It may be damaged or use an unsupported codec.")
    else:
        raise RuntimeError("Unsupported file type for compression")
    size = dest.stat().st_size
    if size >= orig:                              # never hand back something bigger than what was uploaded
        keep = dest.with_suffix(Path(src).suffix.lower()) if ext in IMAGE_EXT else dest
        shutil.copyfile(src, keep)
        if keep != dest:
            dest.unlink()
        dest, size = keep, orig
        note = "This file is already well optimised, so it can't be made smaller without losing quality. You get it back unchanged."
    saved = round((1 - size / orig) * 100, 1) if orig else 0
    return str(dest), {"engine": "ffmpeg" if ext in VIDEO_EXT else "pillow", "original_mb": round(orig / 1048576, 2),
                       "output_mb": round(size / 1048576, 2), "saved_pct": saved, "note": note}


# ------------------------------------------------------------------- workers
def run_job(jid, tool, opts, files, ref, owner=None, seconds=0.0, display_name="audio"):
    prog = _progress(jid)
    work = DATA / jid / "work"
    out = DATA / jid
    fmt = opts.get("format", "wav")
    results, notes, meta = [], [], {}
    try:
        if fmt == "mp3" and not dsp.HAVE_FFMPEG:
            notes.append("MP3 export needs ffmpeg on the server; delivered WAV instead.")
        src = files[0]
        if opts.get("preview") and tool == "stems":          # only the first 30 s: a quick, cheap sample
            a30, sr30 = dsp.load_audio(src, target_sr=44100)
            src = dsp.save_audio(str(out / "preview_input"), a30[:, : 30 * sr30], sr30, "wav")
            notes.append("Preview: only the first 30 seconds were processed.")
        original = {"key": "original", "label": "Original", "url": f"/files/{jid}/{Path(src).name}", "name": Path(src).name}

        if tool == "stems":
            want = set(opts.get("stems") or ["lead_vocal", "backing_vocal", "drums", "bass", "keys", "guitar", "other"])
            res, meta = sep.separate(src, str(work), want, opts.get("quality", "balanced"), fmt, prog)
            for k, label, p in res:
                shutil.move(p, out / Path(p).name)
                results.append(_result(jid, k, label, out / Path(p).name))
            if meta["engine"] == "lite":
                notes.append("Running in LITE mode (no Demucs installed). Install `demucs` for studio-grade separation: pip install demucs")

        elif tool == "clean":
            prog(0.05, "Reading audio")
            audio, sr = dsp.load_audio(src, target_sr=44100)
            if opts.get("isolate_voice"):
                if sep.have_demucs():
                    prog(0.1, "Isolating the voice from background music")
                    res, _ = sep.separate(src, str(work), {"vocals"}, "balanced", "wav", prog)
                    audio, sr = dsp.load_audio(res[0][2], target_sr=44100)
                else:
                    prog(0.1, "Isolating the voice (lite mode)")
                    st = sep._lite(audio, sr, prog)
                    audio = st["vocals"]
                    notes.append("Background-music removal ran in lite mode; install `demucs` for far cleaner isolation.")
            y = dsp.clean_voice(audio, sr, opts, log=lambda m: prog(0.4, m))
            prog(0.9, "Encoding")
            p = dsp.save_audio(str(out / "cleaned"), y, sr, fmt)
            results.append(_result(jid, "cleaned", "Cleaned Voice", p))

        elif tool == "dereverb":
            audio, sr = dsp.load_audio(src, target_sr=44100)
            y = audio
            if opts.get("reverb", True):
                prog(0.2, "Removing reverb tail")
                y = dsp.dereverb(y, sr, float(opts.get("reverb_amount", 0.6)), float(opts.get("room", 0.8)))
            if opts.get("echo", True):
                prog(0.6, "Detecting and removing echo")
                y, delay = dsp.remove_echo(y, sr, float(opts.get("echo_amount", 0.6)))
                meta["echo_delay_ms"] = delay
            if opts.get("denoise_after"):
                y = dsp.denoise(y, sr, 0.4)
            p = dsp.save_audio(str(out / "dry"), y, sr, fmt)
            results.append(_result(jid, "dry", "Dry Signal", p))

        elif tool == "master":
            prog(0.05, "Reading audio")
            loaded = [dsp.load_audio(f, target_sr=44100) for f in files]
            sr = 44100
            if len(files) > 1:
                prog(0.2, f"Mixing {len(files)} tracks")
                lv = opts.get("levels") or [0] * len(files)
                pans = opts.get("pans") or [0] * len(files)
                mix = dsp.mix_stems([a for a, _ in loaded], lv, pans, bool(opts.get("auto_balance", True)))
                mp = dsp.save_audio(str(out / "mix"), mix, sr, fmt)
                results.append(_result(jid, "mix", "Mix (unmastered)", mp))
                audio = mix
            else:
                audio = loaded[0][0]
            prog(0.5, "Applying EQ, compression, stereo width and limiting")
            y, meta = dsp.master(audio, sr, opts.get("preset", "balanced"), float(opts.get("lufs", -14)),
                                 float(opts.get("width", 1.0)))
            p = dsp.save_audio(str(out / "mastered"), y, sr, fmt)
            results.insert(0, _result(jid, "mastered", "Mastered", p))

        elif tool == "clone":
            if not opts.get("consent"):
                raise RuntimeError("Consent is required to clone a voice.")
            if not ref:
                raise RuntimeError("Upload a reference voice sample.")
            p, eng = clone_mod.clone(src, ref, str(out / "cloned"), float(opts.get("similarity", 0.8)), fmt, prog)
            meta["engine"] = eng
            results.append(_result(jid, "cloned", "Cloned Voice", p))
            if eng == "lite":
                notes.append("Built-in engine matches tone colour only. Connect a neural engine via MUSEGO_CLONE_CMD for true voice conversion (see README).")

        elif tool == "compress":
            p, info = compress_file(src, out, opts, prog, display_name)
            results.append(_result(jid, "compressed", "Compressed file", p))
            meta.update({k: v for k, v in info.items() if k != "note"})
            if info.get("note"):
                notes.append(info["note"])

        elif tool == "convert":
            p, info = convert_file(src, out, opts, prog, display_name)
            results.append(_result(jid, "converted", f"{opts.get('target', 'mp3').upper()} file", p))
            meta.update(info)

        # Original is always kept for A/B comparison
        results.insert(0, original) if tool not in ("stems", "convert", "compress") else None
        shutil.rmtree(work, ignore_errors=True)
        _set(jid, status="done", progress=1.0, message="Done", results=results, notes=notes, meta=meta)
        _persist(jid)
        if jobs.get(jid, {}).get("discard"):
            drop_job(jid)
    except Exception as e:  # noqa
        traceback.print_exc()
        if owner and seconds:
            db.add_usage(owner, -seconds)       # failed jobs don't consume minutes
        _set(jid, status="error", message=str(e))
        _persist(jid)


def _duration(path: str) -> float:
    try:
        import soundfile as sf
        return float(sf.info(path).duration)
    except Exception:
        return os.path.getsize(path) / 16000.0      # ~128 kbps estimate for formats libsndfile can't probe


def _plan_checks(opts, tool, qt, folder=None):
    def deny(code, msg, status=403, need="creator"):
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status, {"code": code, "message": msg, "guest": qt["guest"], "need": need})
    if tool not in ("convert", "compress") and opts.get("format", "wav") == "wav" and not qt["wav"]:
        deny("upgrade", "WAV export is available on Creator and above. Choose MP3 or upgrade.")
    if tool == "clone" and not qt["clone"]:
        deny("upgrade", "The voice cloner is available on Creator and above.")
    if opts.get("quality") == "best" and not qt["best"]:
        deny("upgrade", "Best-quality separation is available on the Studio plan.", need="studio")
    return deny


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _already_paid(owner, tool, fp, names, dur) -> bool:
    """True when this owner already paid for this same song with the same tool: identical content, or the same
    file name and length. Only a different file (name, length and audio) is charged again."""
    for r in db.q("SELECT fp, original_name, dur FROM jobs WHERE owner=? AND tool=? AND preview=0 AND status!='error'", (owner, tool)):
        if r["fp"] and r["fp"] == fp:
            return True
        if r["original_name"] == ", ".join(names)[:200] and r["dur"] is not None and abs((r["dur"] or 0) - dur) < 1.0:
            return True
    return False


# ----------------------------------------------------------------------- API
@app.get("/api/health")
def health():
    db.q("SELECT 1")
    return {"ok": True, "engines": sep.engine_info(), "clone": clone_mod.engine_name()}


@app.post("/api/jobs")
async def create_job(
    request: Request,
    response: Response,
    tool: str = Form(...),
    options: str = Form("{}"),
    files: List[UploadFile] = File(...),
    reference: Optional[UploadFile] = File(None),
):
    if tool not in TOOLS:
        raise HTTPException(400, "Unknown tool")
    try:
        opts = json.loads(options)
    except Exception:
        raise HTTPException(400, "Bad options JSON")
    if len(files) > 16:
        raise HTTPException(400, "Too many files")
    # ---- plan enforcement first (guests use the free plan) ----
    user = accounts.current_user(request)
    qt = accounts.quota(request, user, response)
    jid = uuid.uuid4().hex[:12]
    folder = DATA / jid
    folder.mkdir(parents=True)
    limit_mb = qt["upload_mb"]
    nxt = {"free": "creator", "creator": "studio"}.get(qt["plan"], "pro")

    def too_big():
        shutil.rmtree(folder, ignore_errors=True)
        cap = f"{limit_mb / 1024:g} GB" if limit_mb >= 1024 else f"{limit_mb} MB"
        who = {"creator": "Creator (2 GB)", "studio": "Studio (4 GB)", "pro": "a custom Pro plan"}[nxt]
        raise HTTPException(413, {"code": "upgrade", "guest": qt["guest"], "need": nxt,
                                  "message": f"This file is over the {qt['plan_name']} plan's {cap} upload limit. Upgrade to {who} to upload larger files."})

    async def store(up: UploadFile, name: str) -> str:
        ext = Path(up.filename or "").suffix.lower()
        if ext not in (IMAGE_EXT | VIDEO_EXT if tool == "compress" else ALLOWED):
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(400, f"Unsupported file type: {ext or 'unknown'}")
        dest = folder / f"{name}{ext}"
        size = 0
        with open(dest, "wb") as f:
            while chunk := await up.read(1 << 20):
                size += len(chunk)
                if size > limit_mb << 20:
                    f.close(); too_big()
                f.write(chunk)
        return str(dest)

    paths = [await store(u, f"source{i}") for i, u in enumerate(files)]
    ref = await store(reference, "reference") if reference and reference.filename else None
    deny = _plan_checks(opts, tool, qt, folder)
    preview = bool(opts.get("preview")) and tool == "stems"
    eph = tool in EPHEMERAL
    fp = "" if eph else ",".join(_sha(p) for p in paths)
    real_dur = 0.0 if eph else sum(_duration(p) for p in paths)
    if tool in ("convert", "compress"):                       # converting is free: it never uses plan minutes, just a fair-use rate limit
        now = time.time()
        hits = [t for t in _conv_hits.get(qt["owner"], []) if now - t < 3600]
        if len(hits) >= CONVERT_PER_HOUR:
            deny("limit", f"Fair-use limit reached ({CONVERT_PER_HOUR} conversions per hour). Try again later.", 429)
        _conv_hits[qt["owner"]] = hits + [now]
        seconds = 0.0
    else:
        seconds = sum(min(_duration(p), 30) if preview else _duration(p) for p in paths)
        if not preview and not eph and _already_paid(qt["owner"], tool, fp, [u.filename or "" for u in files], real_dur):
            seconds = 0.0                       # the same song again: never charged twice
        if qt["limit_min"] is not None and qt["used_min"] + seconds / 60 > qt["limit_min"]:
            left = max(0, qt["limit_min"] - qt["used_min"])
            deny("limit", f"This needs {seconds/60:.1f} min but you have {left:.1f} min left this month on the {qt['plan_name']} plan.", 402,
                 need="creator" if qt["plan"] == "free" else "studio")
        db.add_usage(qt["owner"], seconds)      # minutes are counted the moment the upload is accepted
    names = [u.filename or "audio" for u in files]
    if not eph:                                  # free tools are never written to the database
        db.x("INSERT INTO jobs(id,owner,tool,status,opts,sources,ref,original_name,seconds,message,created,fp,dur,preview) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (jid, qt["owner"], tool, "running", json.dumps(opts), json.dumps([Path(p).name for p in paths]),
              Path(ref).name if ref else None, ", ".join(names)[:200], seconds, "Queued", int(time.time()), fp, real_dur, int(preview)))
    jobs[jid] = {"id": jid, "tool": tool, "status": "running", "progress": 0.0, "message": "Queued",
                 "results": [], "notes": [], "meta": {}, "created": time.time(),
                 **({"ephemeral": True, "owner": qt["owner"], "name": names[0]} if eph else {})}
    pool.submit(run_job, jid, tool, opts, paths, ref, qt["owner"], seconds, names[0])
    return {"id": jid, "guest": qt["guest"], "charged_seconds": round(seconds, 1),
            "ephemeral": eph, "same_file": bool(tool not in ("convert", "compress") and not eph and not preview and seconds == 0 and real_dur > 0)}


@app.post("/api/jobs/{jid}/regenerate")
def regenerate(jid: str, request: Request, response: Response):
    """Re-run a finished job on the stored original. Free: the minutes were already paid on upload."""
    got = get_job(jid)
    if not got:
        raise HTTPException(404, "Job not found")
    j, r = got
    _check_access(request, r)
    if r["status"] == "running":
        raise HTTPException(409, "This job is still running")
    folder = DATA / jid
    names = json.loads(r["sources"] or "[]")
    paths = [str(folder / n) for n in names]
    if not paths or not all(Path(p).is_file() for p in paths):
        raise HTTPException(410, "The original upload is no longer stored. Please upload it again.")
    opts = json.loads(r["opts"] or "{}")
    user = accounts.current_user(request)
    qt = accounts.quota(request, user, response)
    _plan_checks(opts, r["tool"], qt)
    ref = str(folder / r["ref"]) if r["ref"] and (folder / r["ref"]).is_file() else None
    purge_outputs(jid)
    db.x("UPDATE jobs SET status='running', results='[]', notes='[]', meta='{}', message='Queued', stems_deleted=0, downloaded_at=NULL WHERE id=?", (jid,))
    jobs[jid] = {"id": jid, "tool": r["tool"], "status": "running", "progress": 0.0, "message": "Queued",
                 "results": [], "notes": [], "meta": {}, "created": time.time()}
    pool.submit(run_job, jid, r["tool"], opts, paths, ref, None, 0.0, (r["original_name"] or "audio").split(", ")[0])
    return {"id": jid, "charged_seconds": 0}


@app.post("/api/jobs/{jid}/discard")
def discard(jid: str, request: Request):
    """Called by the page when it is refreshed or closed: free-tool files and results are removed immediately."""
    live = jobs.get(jid)
    if not live or not live.get("ephemeral"):
        return {"ok": True}
    _check_access(request, {"owner": live["owner"]})
    if live["status"] == "running":
        live["discard"] = True
    else:
        drop_job(jid)
    return {"ok": True}


@app.get("/api/jobs/{jid}")
def job(jid: str, request: Request):
    got = get_job(jid)
    if not got:
        raise HTTPException(404, "Job not found or expired")
    _check_access(request, got[1])
    return {k: v for k, v in got[0].items() if k != "created"}


@app.get("/api/library")
def library(request: Request, response: Response):
    owner = accounts.owner_of(request, None, response)
    rows = db.q("SELECT * FROM jobs WHERE owner=? ORDER BY created DESC LIMIT 60", (owner,))
    out = []
    for r in rows:
        j = _row_to_job(r)
        j["has_original"] = all((DATA / r["id"] / n).is_file() for n in json.loads(r["sources"] or "[]"))
        out.append({k: j[k] for k in ("id", "tool", "status", "original_name", "created", "stems_deleted", "delete_at", "seconds", "has_original")})
    return out


@app.delete("/api/library/{jid}")
def library_delete(jid: str, request: Request):
    got = get_job(jid)
    if not got:
        raise HTTPException(404, "Not found")
    _check_access(request, got[1])
    if got[1]["status"] == "running":
        raise HTTPException(409, "Wait for the job to finish first")
    shutil.rmtree(DATA / jid, ignore_errors=True)
    db.x("DELETE FROM jobs WHERE id=?", (jid,))
    jobs.pop(jid, None)
    return {"ok": True}


class DeleteMe(BaseModel):
    password: str


@app.post("/api/me/delete")
def delete_me(body: DeleteMe, request: Request, response: Response):
    """Permanently delete the signed-in account and its files (required by the app stores)."""
    u = accounts.require_user(request)
    if u["role"] == "admin":
        raise HTTPException(400, "Admin accounts can't be deleted here. Ask another admin to remove it.")
    if not db.check_pw(body.password, u["pw_hash"]):
        raise HTTPException(400, "Password is incorrect")
    owner = f"u:{u['id']}"
    for r in db.q("SELECT id FROM jobs WHERE owner=?", (owner,)):
        shutil.rmtree(DATA / r["id"], ignore_errors=True)
        jobs.pop(r["id"], None)
    db.x("DELETE FROM jobs WHERE owner=?", (owner,))
    try: (accounts.AVATARS / f"{u['id']}.jpg").unlink()
    except OSError: pass
    db.x("DELETE FROM usage WHERE owner=?", (owner,))
    db.x("DELETE FROM ticket_messages WHERE ticket_id IN (SELECT id FROM tickets WHERE user_id=?)", (u["id"],))
    db.x("DELETE FROM tickets WHERE user_id=?", (u["id"],))
    db.x("UPDATE transactions SET user_id=NULL WHERE user_id=?", (u["id"],))     # financial records are kept
    db.x("DELETE FROM sessions WHERE user_id=?", (u["id"],))
    db.x("DELETE FROM users WHERE id=?", (u["id"],))
    db.notify("account", "Account deleted by its owner", u["email"], "/admin#users")
    response.delete_cookie("msess", path="/")
    return {"ok": True}


def _mark_downloaded(jid):
    db.x("UPDATE jobs SET downloaded_at=? WHERE id=? AND stems_deleted=0", (int(time.time()), jid))


def _after_free_download(jid, name=None):
    """Free/guest retention: the file is deleted as soon as it has been sent; once nothing downloadable is left
    (or a zip was sent) the whole job, original included, goes too."""
    def run():
        try:
            if name:
                try: (DATA / jid / name).unlink()
                except OSError: pass
            live = jobs.get(jid)
            if live and live.get("ephemeral"):
                rs = live["results"]
            else:
                r = db.q("SELECT results FROM jobs WHERE id=?", (jid,), one=True)
                rs = json.loads((r or {}).get("results") or "[]")
            left = [x for x in rs
                    if x.get("key") != "original" and (DATA / jid / x["name"]).is_file()]
            if not name or not left:
                drop_job(jid)
        except Exception:
            traceback.print_exc()
    return BackgroundTask(run)


@app.get("/files/{jid}/{name}")
def get_file(jid: str, name: str, request: Request, dl: int = 0):
    if "/" in name or ".." in name:
        raise HTTPException(404)
    got = get_job(jid)
    if not got:
        raise HTTPException(404)
    _check_access(request, got[1])
    p = DATA / jid / name
    if not p.is_file():
        raise HTTPException(404, "This file was removed. Regenerate it from your uploads.")
    if dl:
        res = next((x for x in got[0]["results"] if x["name"] == name), None)
        if res and res["key"] != "original":
            if got[1].get("ephemeral") or owner_is_free(got[1]["owner"]):      # free tools / free plan: delete right after the download
                return FileResponse(p, filename=name, background=_after_free_download(jid, name))
            _mark_downloaded(jid)                   # paid plan: starts the 3-day removal clock
        return FileResponse(p, filename=name)
    return FileResponse(p)


@app.get("/api/jobs/{jid}/zip")
def zip_all(jid: str, request: Request):
    got = get_job(jid)
    if not got or got[0]["status"] != "done":
        raise HTTPException(404)
    _check_access(request, got[1])
    zp = DATA / jid / "musego_stems.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:
        for r in got[0]["results"]:
            if r["key"] != "original" and (DATA / jid / r["name"]).is_file():
                z.write(DATA / jid / r["name"], r["name"])
    if got[1].get("ephemeral") or owner_is_free(got[1]["owner"]):
        return FileResponse(zp, filename="musego_stems.zip", background=_after_free_download(jid))
    _mark_downloaded(jid)
    return FileResponse(zp, filename="musego_stems.zip")


seo.register(app, WEB)
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
