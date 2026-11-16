"""Stem separation.

Primary engine : Demucs `htdemucs_6s` (vocals, drums, bass, guitar, piano, other)
                 run as a subprocess so it stays optional.
Vocal split    : `audio-separator` Karaoke model (lead vs backing) when installed,
                 otherwise a mid/side heuristic.
Fallback       : "lite" DSP separation (harmonic/percussive + centre-channel), so the
                 app works without GPU/ML packages. Quality is much lower and the
                 result is flagged `engine: lite`.
"""
from __future__ import annotations

import glob
import importlib.util
import os
import re
import subprocess
import sys
import threading

import numpy as np
from scipy import signal
from scipy.ndimage import median_filter

import dsp

STEM_LABELS = {
    "lead_vocal": "Lead Vocal",
    "backing_vocal": "Backing Vocal",
    "drums": "Drums",
    "bass": "Bass",
    "keys": "Keyboard / Piano",
    "guitar": "Guitar",
    "other": "Other / Synths",
    "instrumental": "Instrumental",
}


def have_demucs() -> bool:
    return importlib.util.find_spec("demucs") is not None


def have_karaoke() -> bool:
    return importlib.util.find_spec("audio_separator") is not None


def engine_info() -> dict:
    return {"demucs": have_demucs(), "karaoke": have_karaoke(), "ffmpeg": dsp.HAVE_FFMPEG}


# ---------------------------------------------------------------- demucs path
_DEMUCS_LOCK = threading.Lock()   # one neural separation at a time: they are CPU-bound and slow each other down


def _run_demucs(path, work, quality, progress):
    if not _DEMUCS_LOCK.acquire(blocking=False):
        progress(0.05, "Waiting for another separation job to finish")
        _DEMUCS_LOCK.acquire()
    try:
        return _run_demucs_locked(path, work, quality, progress)
    finally:
        _DEMUCS_LOCK.release()


def _run_demucs_locked(path, work, quality, progress):
    model = {"fast": "htdemucs_6s", "balanced": "htdemucs_6s", "best": "htdemucs_6s"}[quality]
    shifts = {"fast": 0, "balanced": 1, "best": 3}[quality]
    passes = max(1, shifts)
    cmd = [sys.executable, "-u", "-m", "demucs", "-n", model, "--shifts", str(shifts), "-o", work, path]
    progress(0.08, "Loading the separation model (first run downloads it)")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, bufsize=0)
    tail, line, done_passes, last = [], "", 0, 0
    # tqdm redraws its bar with carriage returns: "  42%|####  | 12.6/30.0 [01:10<01:37, ...]"
    while True:
        ch = proc.stderr.read(1)
        if not ch:
            break
        if ch not in "\r\n":
            line += ch
            continue
        tail.append(line); tail[:] = tail[-12:]
        m = re.search(r"(\d{1,3})%\|", line)
        if m:
            pct = int(m.group(1))
            if pct + 30 < last:               # bar restarted -> next shift pass
                done_passes = min(passes - 1, done_passes + 1)
            last = pct
            overall = (done_passes + pct / 100) / passes
            eta = re.search(r"<([\d:]+)", line)
            msg = f"Separating stems with Demucs: {int(overall * 100)}%"
            if passes > 1:
                msg += f" (pass {done_passes + 1}/{passes})"
            if eta:
                msg += f" · about {eta.group(1)} left in this pass"
            progress(0.10 + 0.60 * overall, msg)
        line = ""
    if proc.wait() != 0:
        raise RuntimeError("Demucs failed: " + " ".join(tail)[-400:])
    folder = glob.glob(os.path.join(work, model, "*"))[0]
    out = {}
    for name in ("vocals", "drums", "bass", "guitar", "piano", "other"):
        a, sr = dsp.load_audio(os.path.join(folder, name + ".wav"))
        out[name] = a
    return out, sr


def _frame_db(x, sr, win=0.02):
    """Short-time level in dBFS, one value per `win` seconds (mono mix of the channels)."""
    m = np.abs(x).mean(axis=0) if x.ndim > 1 else np.abs(x)
    n = max(1, int(sr * win))
    k = len(m) // n
    rms = np.sqrt((m[: k * n].reshape(k, n) ** 2).mean(axis=1) + 1e-14)
    return 20 * np.log10(rms + 1e-9), n


def _gate(x, sr, floor_db=-38.0, hold=0.12, release=0.25, other=None, margin_db=9.0):
    """Silence a stem when it isn't really playing. The gate opens when the stem is within `floor_db` of its own
    loud passages (and, if `other` is given, clearly louder than the other stem), and closes with smooth fades so
    there are no clicks and no leftover bleed or hiss in the gaps."""
    lv, n = _frame_db(x, sr)
    ref = np.percentile(lv, 95)
    open_ = lv > ref + floor_db
    if other is not None:
        # quiet frames must also beat the other voice's level (that's bleed); frames near the stem's own peak always stay
        lo, _ = _frame_db(other, sr)
        open_ &= (lv > lo - margin_db) | (lv > ref - 18.0)
    # remove blips shorter than 60 ms, then hold the gate open through short dips (breaths between notes)
    open_ = median_filter(open_.astype(np.uint8), size=3).astype(bool)
    hold_n = max(1, int(hold / 0.02))
    grown = np.convolve(open_.astype(float), np.ones(hold_n), mode="same") > 0
    env = grown.astype(float)
    rel_n = max(1, int(release / 0.02))
    # asymmetric smoothing: instant-ish attack, slow release
    sm = np.empty_like(env); cur = 0.0
    a_up, a_dn = 0.6, 1.0 / rel_n
    for i, v in enumerate(env):
        cur += (v - cur) * (a_up if v > cur else a_dn)
        sm[i] = cur
    g = np.repeat(sm, n)
    g = np.pad(g, (0, max(0, x.shape[-1] - len(g))), mode="edge")[: x.shape[-1]]
    k = int(sr * 0.01)
    g = np.convolve(g, np.ones(k) / k, mode="same")
    return (x * g).astype(np.float32)


def _complementary(vocals, lead_est, sr, power=2.0):
    """Give every time-frequency bin to ONE of lead/backing (no two voices fighting for the same bin).
    Masks are built from the neural/stereo lead estimate and its complement, then applied to the real vocal stem,
    so lead + backing still add back up to the full vocal."""
    n = 4096
    out_len = vocals.shape[1]
    _, _, V0 = signal.stft(vocals[0], sr, nperseg=n, noverlap=n * 3 // 4)
    _, _, V1 = signal.stft(vocals[1], sr, nperseg=n, noverlap=n * 3 // 4)
    _, _, L0 = signal.stft(lead_est[0][:out_len], sr, nperseg=n, noverlap=n * 3 // 4)
    _, _, L1 = signal.stft(lead_est[1][:out_len], sr, nperseg=n, noverlap=n * 3 // 4)
    eL = (np.abs(L0) ** 2 + np.abs(L1) ** 2)
    eV = (np.abs(V0) ** 2 + np.abs(V1) ** 2) + 1e-12
    eB = np.maximum(eV - eL, 0.0) + 1e-12
    eL = median_filter(eL, size=(3, 3)) + 1e-12
    eB = median_filter(eB, size=(3, 3)) + 1e-12
    ml = eL ** (power / 2) / (eL ** (power / 2) + eB ** (power / 2))
    ml = np.clip((ml - 0.5) * 1.6 + 0.5, 0, 1)          # steeper: ambiguous bins settle one way or the other
    mb = 1 - ml

    def synth(Z):
        _, y = signal.istft(Z, sr, nperseg=n, noverlap=n * 3 // 4)
        y = y[:out_len]
        return np.pad(y, (0, out_len - len(y))).astype(np.float32)

    lead = np.stack([synth(V0 * ml), synth(V1 * ml)])
    back = np.stack([synth(V0 * mb), synth(V1 * mb)])
    return lead, back


def _clean_pair(vocals, lead_est, sr):
    lead, back = _complementary(vocals, lead_est, sr)
    # each voice is silent whenever it isn't singing: the lead track is empty in backing-only parts and vice versa
    lead = _gate(lead, sr, floor_db=-34.0, other=back, margin_db=6.0)
    back = _gate(back, sr, floor_db=-34.0, other=lead, margin_db=3.0)
    return lead, back


def _split_vocals(vocals, sr, work, progress, neural=False):
    """Return (lead, backing)."""
    if neural and have_karaoke():
        try:
            from audio_separator.separator import Separator
            progress(0.7, "Splitting lead and backing vocals with a karaoke model")
            tmp = os.path.join(work, "vox.wav")
            import soundfile as sf
            sf.write(tmp, vocals.T, sr)
            sep = Separator(output_dir=work)
            sep.load_model(model_filename="UVR_MDXNET_KARA_2.onnx")
            files = sep.separate(tmp)
            lead_f = next(f for f in files if "Vocals" in f or "(Vocals)" in f)
            lead, lsr = dsp.load_audio(os.path.join(work, os.path.basename(lead_f)), target_sr=sr)
            n = min(lead.shape[1], vocals.shape[1])
            if lead.shape[0] < 2:
                lead = np.repeat(lead, 2, axis=0)
            lead = np.pad(lead[:, :n], ((0, 0), (0, vocals.shape[1] - n)))
            return _clean_pair(vocals, lead, sr)
        except Exception:
            pass  # fall through to heuristic
    # Heuristic (no neural model): lead is centre-panned AND dominant; backing is
    # everything wide or decorrelated. Soft time-frequency mask on L/R coherence;
    # backing = vocals - lead so no vocal energy is ever lost.
    progress(0.7, "Splitting lead and backing vocals (stereo-field method)")
    if vocals.shape[0] < 2:
        return vocals, np.zeros_like(vocals)
    n = 4096
    _, _, L = signal.stft(vocals[0], sr, nperseg=n, noverlap=n * 3 // 4)
    _, _, R = signal.stft(vocals[1], sr, nperseg=n, noverlap=n * 3 // 4)
    M, S = (L + R) / 2, (L - R) / 2
    # side-to-mid energy ratio, smoothed over time/frequency so the mask is stable
    em = median_filter(np.abs(M) ** 2, size=(3, 5))
    es = median_filter(np.abs(S) ** 2, size=(3, 5))
    coh = em / (em + es + 1e-12)
    mask = np.clip((coh - 0.80) / 0.18, 0.0, 1.0) ** 2   # only strongly-centred bins are "lead"
    n_out = vocals.shape[1]

    def synth(Z):
        _, y = signal.istft(Z, sr, nperseg=n, noverlap=n * 3 // 4)
        y = y[:n_out]
        return np.pad(y, (0, n_out - len(y))).astype(np.float32)

    lead_m = synth(M * mask)
    return _clean_pair(vocals, np.stack([lead_m, lead_m]), sr)


# ------------------------------------------------------------------ lite path
def _split_keys(other, sr, amount=0.85):
    """Demucs' piano stem only catches acoustic piano; electric piano, organ, synth pads and keyboard layers end up
    in "other". Pull the sustained, tonal (harmonic) part of "other" into the keyboard stem so no keyboard is lost.
    Returns (keys_extra, other_rest); the two always add back up to `other`."""
    n = 4096
    out_len = other.shape[1]
    Z = [signal.stft(other[c], sr, nperseg=n, noverlap=n * 3 // 4)[2] for c in range(other.shape[0])]
    mag = sum(np.abs(z) for z in Z) / len(Z)
    f = np.linspace(0, sr / 2, mag.shape[0])
    harm = median_filter(mag, size=(1, 17))     # smooth along time: sustained notes
    perc = median_filter(mag, size=(17, 1))     # smooth along frequency: clicks, hats, noise
    mh = harm ** 2 / (harm ** 2 + perc ** 2 + 1e-12)
    mh = np.clip((mh - 0.35) / 0.4, 0, 1) * amount
    mh = mh * (f > 60)[:, None]                  # sub-bass stays out of the keyboard

    def synth(zs):
        ys = []
        for z in zs:
            _, y = signal.istft(z, sr, nperseg=n, noverlap=n * 3 // 4)
            y = y[:out_len]
            ys.append(np.pad(y, (0, out_len - len(y))))
        return np.stack(ys).astype(np.float32)

    extra = synth([z * mh for z in Z])
    return extra, (other - extra).astype(np.float32)


def _lite(x, sr, progress):
    progress(0.15, "Lite mode: separating by harmonic/percussive and stereo-field analysis")
    if x.shape[0] == 1:
        x = np.repeat(x, 2, axis=0)
    mid = (x[0] + x[1]) / 2
    n = 4096
    _, _, Z = signal.stft(mid, sr, nperseg=n, noverlap=n * 3 // 4)
    mag = np.abs(Z)
    harm = median_filter(mag, size=(1, 17))
    perc = median_filter(mag, size=(17, 1))
    mh = harm ** 2 / (harm ** 2 + perc ** 2 + 1e-12)
    mp = 1 - mh
    f = np.linspace(0, sr / 2, Z.shape[0])

    def synth(mask):
        _, y = signal.istft(Z * mask, sr, nperseg=n, noverlap=n * 3 // 4)
        y = y[: len(mid)]
        return np.pad(y, (0, len(mid) - len(y))).astype(np.float32)

    low = (f < 180)[:, None]
    voc_band = ((f > 180) & (f < 9000))[:, None]
    drums = synth(mp)
    bass = synth(mh * low)
    vox_mask = mh * voc_band
    voc = synth(vox_mask)
    other = synth(mh * (~low) * (~voc_band) + mh * voc_band * 0.0)
    # Centre-panned content is more likely vocal: use side info to refine
    side = (x[0] - x[1]) / 2
    pan_ratio = np.abs(mid) / (np.abs(mid) + np.abs(side) + 1e-9)
    pr = signal.medfilt(pan_ratio, 2049) if len(pan_ratio) < 5e6 else pan_ratio
    voc = voc * np.clip((pr - 0.4) * 2.5, 0.2, 1.0)
    others = (mid - drums - bass - voc).astype(np.float32)
    st = lambda a: np.stack([a, a])
    return {"vocals": st(voc), "drums": st(drums), "bass": st(bass), "guitar": None, "piano": None, "other": st(others)}


# ----------------------------------------------------------------- public API
def separate(path, work, want, quality, fmt, progress):
    """Return (results, meta). results = list of (key, label, file path)."""
    os.makedirs(work, exist_ok=True)
    progress(0.03, "Reading audio")
    if have_demucs():
        # Demucs crashes on mono files (voice memos etc.): always hand it a clean 44.1 kHz stereo WAV.
        audio, sr0 = dsp.load_audio(path, target_sr=44100)
        if audio.shape[0] < 2:
            audio = np.repeat(audio, 2, axis=0)
        path = dsp.save_audio(os.path.join(work, "input_stereo"), audio[:2], sr0, "wav")
        stems, sr = _run_demucs(path, work, quality, progress)
        engine = "demucs"
    else:
        audio, sr = dsp.load_audio(path, target_sr=44100)
        stems = _lite(audio, sr, progress)
        engine = "lite"

    out = {}
    # Demucs' stems don't add up to the original exactly: whatever is missing goes to "other" instead of being lost.
    try:
        n = min(audio.shape[1], *[v.shape[1] for v in stems.values() if v is not None])
        got = sum(v[:, :n] for v in stems.values() if v is not None)
        mix = audio[:2, :n] if audio.shape[0] >= 2 else np.repeat(audio, 2, axis=0)[:, :n]
        if stems.get("other") is not None and mix.shape == got.shape:
            stems["other"] = (stems["other"][:, :n] + (mix - got)).astype(np.float32)
            for k in stems:
                if stems[k] is not None:
                    stems[k] = stems[k][:, :n]
    except Exception:
        pass
    if "keys" in want and stems.get("piano") is not None and stems.get("other") is not None:
        progress(0.74, "Recovering keyboard parts (electric piano, organ, synth keys)")
        extra, rest = _split_keys(stems["other"], sr)
        stems["piano"] = (stems["piano"] + extra).astype(np.float32)
        stems["other"] = rest
    vox = stems["vocals"]
    if vox.shape[0] < 2:
        vox = np.repeat(vox, 2, axis=0)
    if {"lead_vocal", "backing_vocal"} & set(want):
        lead, back = _split_vocals(vox, sr, work, progress, neural=(quality != "fast"))
        out["lead_vocal"], out["backing_vocal"] = lead, back
    elif "vocals" in want:
        out["lead_vocal"] = vox
    out["drums"] = stems["drums"]
    out["bass"] = stems["bass"]
    if stems.get("piano") is not None:
        out["keys"] = stems["piano"]
    if stems.get("guitar") is not None:
        out["guitar"] = stems["guitar"]
    out["other"] = stems["other"]
    if "instrumental" in want:
        inst = sum(stems[k] for k in ("drums", "bass", "guitar", "piano", "other") if stems.get(k) is not None)
        out["instrumental"] = inst

    results = []
    keys = [k for k in out if k in want or (k == "lead_vocal" and "vocals" in want)]
    for i, k in enumerate(keys):
        progress(0.8 + 0.18 * i / max(1, len(keys)), f"Encoding {STEM_LABELS[k]}")
        p = dsp.save_audio(os.path.join(work, k), out[k], sr, fmt)
        results.append((k, STEM_LABELS[k], p))
    return results, {"engine": engine, "sr": sr}
