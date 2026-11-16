"""Musego DSP toolkit.

All functions work on float32 arrays shaped (channels, samples) unless a name
ends in `_1d`, in which case they take a single channel.
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile

import numpy as np
from scipy import signal
from scipy.ndimage import maximum_filter1d, minimum_filter1d, uniform_filter1d, uniform_filter

EPS = 1e-12


def _ensure_ffmpeg() -> bool:
    """Use system ffmpeg, else the static binary bundled by `imageio-ffmpeg` (no Homebrew needed)."""
    if shutil.which("ffmpeg"):
        return True
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        bindir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".bin")
        os.makedirs(bindir, exist_ok=True)
        link = os.path.join(bindir, "ffmpeg")
        if not os.path.exists(link):
            os.symlink(exe, link)
        os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")
        return shutil.which("ffmpeg") is not None
    except Exception:
        return False


HAVE_FFMPEG = _ensure_ffmpeg()


# --------------------------------------------------------------------------- IO
def load_audio(path: str, target_sr: int | None = None):
    """Return (audio[ch, n] float32, sr). Falls back to ffmpeg for odd formats."""
    import soundfile as sf

    try:
        data, sr = sf.read(path, always_2d=True, dtype="float32")
    except Exception:
        if not HAVE_FFMPEG:
            raise RuntimeError(
                "Could not decode this file. Install ffmpeg (brew install ffmpeg) or upload WAV/FLAC/MP3."
            )
        with tempfile.TemporaryDirectory() as td:
            tmp = os.path.join(td, "in.wav")
            subprocess.run(["ffmpeg", "-y", "-i", path, "-vn", tmp], check=True, capture_output=True)
            data, sr = sf.read(tmp, always_2d=True, dtype="float32")
    audio = np.ascontiguousarray(data.T)
    if target_sr and sr != target_sr:
        g = math.gcd(sr, target_sr)
        audio = signal.resample_poly(audio, target_sr // g, sr // g, axis=1).astype(np.float32)
        sr = target_sr
    return audio, sr


def save_audio(path_no_ext: str, audio: np.ndarray, sr: int, fmt: str = "wav") -> str:
    """Write audio and return the final path. mp3 needs ffmpeg, otherwise wav."""
    import soundfile as sf

    audio = np.clip(audio, -1.0, 1.0)
    wav_path = path_no_ext + ".wav"
    sf.write(wav_path, audio.T, sr, subtype="PCM_24")
    if fmt == "mp3" and HAVE_FFMPEG:
        mp3 = path_no_ext + ".mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-i", wav_path, "-codec:a", "libmp3lame", "-b:a", "320k", mp3],
            check=True, capture_output=True,
        )
        os.remove(wav_path)
        return mp3
    return wav_path


def mono(x: np.ndarray) -> np.ndarray:
    return x.mean(axis=0)


def per_channel(fn):
    def wrap(x, *a, **k):
        return np.stack([fn(c, *a, **k) for c in x]).astype(np.float32)
    return wrap


def db(x):
    return 20 * np.log10(np.maximum(x, EPS))


def undb(x):
    return 10 ** (x / 20)


# ----------------------------------------------------------------- basic filters
def _sos_apply(sos, x):
    return signal.sosfiltfilt(sos, x)


@per_channel
def remove_rumble(x, sr, cutoff=85.0):
    """Mic rumble / handling noise / AC thump: steep zero-phase high-pass."""
    sos = signal.butter(4, cutoff, "highpass", fs=sr, output="sos")
    return _sos_apply(sos, x)


def detect_hum_freq(x1d: np.ndarray, sr: int) -> tuple[float | None, float]:
    """Return (mains frequency, prominence dB) – 50 or 60 Hz, or None."""
    f, p = signal.welch(x1d, sr, nperseg=min(len(x1d), 1 << 16))
    best, best_prom = None, 0.0
    for base in (50.0, 60.0):
        prom = 0.0
        for k in (1, 2, 3, 4):
            fc = base * k
            if fc > sr / 2 * 0.9:
                break
            peak = p[(f > fc - 0.7) & (f < fc + 0.7)]
            around = p[((f > fc - 12) & (f < fc - 4)) | ((f > fc + 4) & (f < fc + 12))]
            if len(peak) and len(around):
                prom = max(prom, 10 * math.log10((peak.max() + EPS) / (np.median(around) + EPS)))
        if prom > best_prom:
            best, best_prom = base, prom
    return (best if best_prom > 6 else None), best_prom


def remove_hum(x, sr, freq=None, harmonics=10, q=40.0):
    """Notch out mains hum (50/60 Hz) and its harmonics. Auto-detects if freq is None."""
    if freq is None:
        freq, _ = detect_hum_freq(mono(x), sr)
    if freq is None:
        return x, None
    y = x.copy()
    for k in range(1, harmonics + 1):
        fc = freq * k
        if fc >= sr / 2 * 0.95:
            break
        b, a = signal.iirnotch(fc, q * (1 + 0.1 * k), fs=sr)
        sos = signal.tf2sos(b, a)
        y = np.stack([_sos_apply(sos, c) for c in y])
    return y.astype(np.float32), freq


def _smooth_env(x, sr, ms):
    win = max(1, int(sr * ms / 1000))
    return np.sqrt(np.maximum(uniform_filter1d(x.astype(np.float64) ** 2, win, mode="nearest"), 0))


def _smooth_gain(g, sr, ms):
    win = max(1, int(sr * ms / 1000))
    return uniform_filter1d(g, win, mode="nearest")


# ------------------------------------------------------------------- plosives
@per_channel
def remove_plosives(x, sr, amount=0.7):
    """Tame 'p' / 'b' blasts: dynamically attenuate energy below ~220 Hz
    only when it spikes far above the speaker's typical low-end level."""
    sos = signal.butter(4, 220.0, "lowpass", fs=sr, output="sos")
    low = _sos_apply(sos, x)
    env = _smooth_env(low, sr, 12)
    ref = np.percentile(env[env > 1e-5], 75) if np.any(env > 1e-5) else 1.0
    thr = ref * (2.2 - 0.9 * amount)
    gain = np.minimum(1.0, thr / np.maximum(env, EPS)) ** (1.0 + 1.5 * amount)
    gain = _smooth_gain(gain, sr, 6)
    return x - low * (1.0 - gain)


# --------------------------------------------------------------------- de-ess
@per_channel
def deess(x, sr, amount=0.6, lo=5000.0, hi=10000.0):
    """Split-band de-esser: compress only the sibilant band when it spikes."""
    hi = min(hi, sr / 2 * 0.92)
    sos = signal.butter(4, [lo, hi], "bandpass", fs=sr, output="sos")
    band = _sos_apply(sos, x)
    env = _smooth_env(band, sr, 4)
    ref = np.percentile(env[env > 1e-6], 70) if np.any(env > 1e-6) else 1.0
    thr = ref * (1.8 - 0.8 * amount)
    ratio = 2.0 + 6.0 * amount
    over = np.maximum(env / thr, 1.0)
    gain = over ** (-(1 - 1 / ratio))
    gain = _smooth_gain(gain, sr, 3)
    return x - band * (1.0 - gain)


# ----------------------------------------------------------------- clicks/pops
@per_channel
def declick(x, sr, sensitivity=0.6):
    """Remove mouth clicks, digital ticks and pops via outlier detection + interpolation."""
    r = x - signal.medfilt(x.astype(np.float64), 5)
    mad = np.median(np.abs(r)) * 1.4826 + EPS
    k = 16.0 - 9.0 * sensitivity
    bad = np.abs(r) > k * mad
    if not bad.any():
        return x
    bad = maximum_filter1d(bad.astype(np.uint8), size=7).astype(bool)
    # don't touch long stretches (likely real transients, not clicks)
    idx = np.flatnonzero(~bad)
    if len(idx) < 2:
        return x
    y = x.copy()
    bi = np.flatnonzero(bad)
    y[bi] = np.interp(bi, idx, x[idx])
    return y


# ------------------------------------------------------------ spectral denoise
def _stft(x, sr, n=2048):
    return signal.stft(x, sr, nperseg=n, noverlap=n * 3 // 4, boundary="zeros", padded=True)


def _istft(Z, sr, n=2048, length=None):
    _, y = signal.istft(Z, sr, nperseg=n, noverlap=n * 3 // 4, boundary=True)
    if length is not None:
        y = y[:length] if len(y) >= length else np.pad(y, (0, length - len(y)))
    return y


def _noise_profile(mag, quantile=0.15):
    energy = mag.sum(axis=0)
    quiet = energy <= np.quantile(energy, quantile)
    if quiet.sum() < 3:
        quiet = energy <= np.quantile(energy, 0.3)
    return mag[:, quiet].mean(axis=1), mag[:, quiet].std(axis=1)


@per_channel
def denoise(x, sr, strength=0.6):
    """Broadband noise / hiss / room tone removal with spectral gating.

    The noise profile is learned from the quietest part of the file, then a
    smoothed spectral-subtraction gain is applied (smoothing prevents 'musical
    noise' artifacts)."""
    n = 2048
    _, _, Z = _stft(x, sr, n)
    mag = np.abs(Z)
    mu, sd = _noise_profile(mag)
    noise_pow = (mu + 1.0 * sd) ** 2
    alpha = 1.2 + 2.8 * strength
    floor = undb(-(10 + 28 * strength))
    pow_ = mag ** 2
    gain = np.sqrt(np.maximum(1.0 - alpha * noise_pow[:, None] / (pow_ + EPS), 0.0))
    gain = np.maximum(gain, floor)
    gain = uniform_filter(gain, size=(3, 5), mode="nearest")      # freq x time smoothing
    gain = np.maximum(gain, floor)
    y = _istft(Z * gain, sr, n, length=len(x))
    return y.astype(np.float32)


# ------------------------------------------------------------- reverb / echo
@per_channel
def dereverb(x, sr, amount=0.6, rt60=0.7):
    """Late-reverb suppression (Lebart-style): estimates the decaying reverb tail
    from earlier frames and spectrally subtracts it."""
    n, hop = 2048, 512
    _, _, Z = signal.stft(x, sr, nperseg=n, noverlap=n - hop, boundary="zeros", padded=True)
    P = np.abs(Z) ** 2
    hop_s = hop / sr
    decay = math.exp(-13.8 * hop_s / max(0.1, rt60 * (1.4 - 0.6 * amount)))
    D = max(2, int(round(0.04 / hop_s)))               # early reflections are kept (~40 ms)
    late = np.zeros_like(P)
    tail = np.zeros(P.shape[0])
    for t in range(P.shape[1]):
        src = P[:, t - D] if t >= D else 0.0
        tail = np.maximum(src, tail * decay)
        late[:, t] = tail * (decay ** D)
    over = 0.6 + 3.4 * amount
    floor = undb(-(8 + 24 * amount))
    gain = np.sqrt(np.maximum(1.0 - over * late / (P + EPS), 0.0))
    gain = np.maximum(gain, floor)
    gain = uniform_filter(gain, size=(3, 3), mode="nearest")
    _, y = signal.istft(Z * gain, sr, nperseg=n, noverlap=n - hop, boundary=True)
    return (y[: len(x)] if len(y) >= len(x) else np.pad(y, (0, len(x) - len(y)))).astype(np.float32)


def detect_echo_delay(x1d, sr, lo_ms=60, hi_ms=600):
    """Find the dominant discrete-echo delay from the envelope autocorrelation."""
    hop = int(sr * 0.005)
    env = _smooth_env(np.abs(x1d), sr, 5)[::hop]
    env = env - env.mean()
    ac = signal.correlate(env, env, mode="full", method="fft")[len(env) - 1:]
    ac /= ac[0] + EPS
    lo, hi = int(lo_ms / 5), min(int(hi_ms / 5), len(ac) - 1)
    if hi <= lo:
        return None, 0.0
    k = lo + int(np.argmax(ac[lo:hi]))
    return k * hop, float(ac[k])


def remove_echo(x, sr, amount=0.6):
    """Remove slap-back / discrete echoes by subtracting a delayed, scaled copy in the spectral domain."""
    delay, strength = detect_echo_delay(mono(x), sr)
    if delay is None or strength < 0.08:
        return dereverb(x, sr, amount * 0.6), None
    n, hop = 2048, 512
    D = max(1, int(round(delay / hop)))
    g = min(0.9, max(0.15, strength * 1.2))
    out = []
    for c in x:
        _, _, Z = signal.stft(c, sr, nperseg=n, noverlap=n - hop, boundary="zeros", padded=True)
        mag = np.abs(Z)
        clean = mag.copy()
        for t in range(D, mag.shape[1]):               # recursive: subtract echo of already-cleaned signal
            clean[:, t] = np.maximum(mag[:, t] - amount * g * clean[:, t - D], mag[:, t] * undb(-20))
        gain = clean / (mag + EPS)
        gain = uniform_filter(gain, size=(3, 3), mode="nearest")
        _, y = signal.istft(Z * gain, sr, nperseg=n, noverlap=n - hop, boundary=True)
        out.append(y[: len(c)] if len(y) >= len(c) else np.pad(y, (0, len(c) - len(y))))
    return dereverb(np.stack(out).astype(np.float32), sr, amount * 0.4), round(delay / sr * 1000)


# ------------------------------------------------------------------ mastering
def _rbj(kind, f0, gain_db, q, fs):
    A = 10 ** (gain_db / 40)
    w0 = 2 * math.pi * f0 / fs
    cw, sw = math.cos(w0), math.sin(w0)
    al = sw / (2 * q)
    if kind == "peak":
        b = [1 + al * A, -2 * cw, 1 - al * A]
        a = [1 + al / A, -2 * cw, 1 - al / A]
    elif kind == "lowshelf":
        s = 2 * math.sqrt(A) * al
        b = [A * ((A + 1) - (A - 1) * cw + s), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - s)]
        a = [(A + 1) + (A - 1) * cw + s, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - s]
    else:  # highshelf
        s = 2 * math.sqrt(A) * al
        b = [A * ((A + 1) + (A - 1) * cw + s), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - s)]
        a = [(A + 1) - (A - 1) * cw + s, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - s]
    return signal.tf2sos(b, a)


def eq(x, sr, bands):
    sos = np.vstack([_rbj(k, f, g, q, sr) for (k, f, g, q) in bands if abs(g) > 0.01])
    return np.stack([signal.sosfilt(sos, c) for c in x]).astype(np.float32)


def compress(x, sr, thr_db=-18.0, ratio=2.0, attack_ms=20, release_ms=160, makeup_db=0.0):
    """Stereo-linked feed-forward compressor (offline, smooth)."""
    level = _smooth_env(np.sqrt((x ** 2).mean(axis=0)), sr, 10)
    over = np.maximum(db(level) - thr_db, 0.0)
    red = over * (1 - 1 / ratio)
    red = maximum_filter1d(red, max(1, int(sr * attack_ms / 1000)), mode="nearest")
    red = _smooth_gain(red, sr, release_ms)
    return (x * undb(-red + makeup_db)).astype(np.float32)


def limiter(x, sr, ceiling_db=-1.0, lookahead_ms=5.0):
    ceil = undb(ceiling_db)
    look = max(2, int(sr * lookahead_ms / 1000))
    peak = np.abs(x).max(axis=0)
    need = np.minimum(1.0, ceil / np.maximum(peak, EPS))
    g = minimum_filter1d(need, size=look * 2 + 1, mode="nearest")
    g = uniform_filter1d(g, size=look * 2 + 1, mode="nearest")
    return (x * g).astype(np.float32)


def measure_lufs(x, sr):
    try:
        import pyloudnorm as pyln
        meter = pyln.Meter(sr)
        v = meter.integrated_loudness(x.T if x.shape[0] > 1 else x[0])
        if np.isfinite(v):
            return float(v)
    except Exception:
        pass
    # Fallback: K-weighting-ish (high-pass + high shelf) mean-square
    sos = np.vstack([signal.butter(2, 60, "highpass", fs=sr, output="sos"), _rbj("highshelf", 2000, 4.0, 0.7, sr)])
    y = np.stack([signal.sosfilt(sos, c) for c in x])
    return float(-0.691 + 10 * math.log10(np.mean(y ** 2) * x.shape[0] + EPS))


def stereo_width(x, width=1.0):
    if x.shape[0] < 2:
        return x
    m, s = (x[0] + x[1]) / 2, (x[0] - x[1]) / 2
    return np.stack([m + s * width, m - s * width]).astype(np.float32)


PRESETS = {
    "balanced": dict(eq=[("lowshelf", 90, 1.0, 0.7), ("peak", 300, -1.5, 1.0), ("peak", 3500, 1.0, 0.9), ("highshelf", 10000, 1.5, 0.7)], comp=(-20, 2.0), glue=1.0),
    "pop":      dict(eq=[("lowshelf", 100, 1.5, 0.7), ("peak", 250, -2.0, 1.0), ("peak", 4000, 1.5, 0.9), ("highshelf", 11000, 2.5, 0.7)], comp=(-22, 2.5), glue=1.5),
    "hiphop":   dict(eq=[("lowshelf", 70, 3.0, 0.7), ("peak", 400, -2.0, 1.0), ("peak", 3000, 1.0, 1.0), ("highshelf", 9000, 1.5, 0.7)], comp=(-20, 3.0), glue=2.0),
    "rock":     dict(eq=[("lowshelf", 80, 1.5, 0.7), ("peak", 500, -1.5, 1.0), ("peak", 2500, 2.0, 0.9), ("highshelf", 8000, 1.0, 0.7)], comp=(-18, 2.5), glue=2.0),
    "acoustic": dict(eq=[("lowshelf", 80, 0.0, 0.7), ("peak", 200, -1.0, 1.0), ("peak", 5000, 1.0, 0.8), ("highshelf", 12000, 2.0, 0.7)], comp=(-24, 1.8), glue=0.8),
    "vocal":    dict(eq=[("peak", 200, -2.0, 1.0), ("peak", 3000, 2.0, 0.9), ("highshelf", 10000, 2.5, 0.7)], comp=(-24, 3.0), glue=1.5),
    "edm":      dict(eq=[("lowshelf", 60, 2.5, 0.7), ("peak", 350, -2.0, 1.0), ("highshelf", 10000, 2.5, 0.7)], comp=(-18, 3.0), glue=2.5),
}


def master(x, sr, preset="balanced", target_lufs=-14.0, width=1.0, ceiling_db=-1.0):
    p = PRESETS.get(preset, PRESETS["balanced"])
    hp = signal.butter(2, 28, "highpass", fs=sr, output="sos")
    y = np.stack([signal.sosfilt(hp, c) for c in x]).astype(np.float32)
    y = eq(y, sr, p["eq"])
    y = compress(y, sr, thr_db=p["comp"][0], ratio=p["comp"][1], makeup_db=p["glue"])
    y = stereo_width(y, width)
    before = measure_lufs(y, sr)
    for _ in range(3):                                    # converge on target through the limiter
        cur = measure_lufs(y, sr)
        if abs(cur - target_lufs) < 0.3:
            break
        y = y * undb(target_lufs - cur)
        y = limiter(y, sr, ceiling_db)
    y = limiter(y, sr, ceiling_db)
    return y, {"input_lufs": round(before, 1), "output_lufs": round(measure_lufs(y, sr), 1),
               "peak_db": round(float(db(np.abs(y).max())), 1)}


def mix_stems(stems, gains_db=None, pans=None, auto_balance=True):
    """Sum equal-length (ch, n) stems. Optionally level-match each stem first."""
    n = max(s.shape[1] for s in stems)
    out = np.zeros((2, n), dtype=np.float32)
    for i, s in enumerate(stems):
        s = np.pad(s, ((0, 0), (0, n - s.shape[1])))
        if s.shape[0] == 1:
            s = np.repeat(s, 2, axis=0)
        if auto_balance:
            rms = math.sqrt(float(np.mean(s ** 2)) + EPS)
            s = s * (undb(-20) / rms)
        g = undb(gains_db[i]) if gains_db else 1.0
        pan = (pans[i] if pans else 0.0)                    # -1..1
        l, r = math.cos((pan + 1) * math.pi / 4), math.sin((pan + 1) * math.pi / 4)
        out[0] += s[0] * g * l * math.sqrt(2)
        out[1] += s[1] * g * r * math.sqrt(2)
    return out


# ------------------------------------------------------------- voice cleaning
def clean_voice(x, sr, o: dict, log=lambda m: None):
    """Full vocal restoration chain. `o` holds boolean/float options."""
    y = x
    if o.get("rumble", True):
        log("Removing mic rumble")
        y = remove_rumble(y, sr)
    if o.get("hum", True):
        log("Detecting and notching mains hum")
        y, f = remove_hum(y, sr)
        log(f"Hum found at {f:.0f} Hz" if f else "No hum detected")
    if o.get("clicks", True):
        log("Repairing clicks and pops")
        y = declick(y, sr, o.get("click_sens", 0.6))
    if o.get("plosives", True):
        log("Taming plosives")
        y = remove_plosives(y, sr, o.get("plosive_amount", 0.7))
    if o.get("denoise", True):
        log("Removing noise and hiss")
        y = denoise(y, sr, o.get("denoise_strength", 0.6))
    if o.get("dereverb", False):
        log("Removing room reverb")
        y = dereverb(y, sr, o.get("reverb_amount", 0.5))
    if o.get("deess", True):
        log("De-essing")
        y = deess(y, sr, o.get("deess_amount", 0.6))
    return y
