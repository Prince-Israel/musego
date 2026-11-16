"""Voice cloner / voice conversion.

Engines
-------
* External engine (recommended): set MUSEGO_CLONE_CMD to a command template that
  runs a real voice-conversion model (RVC, OpenVoice, Seed-VC ...). Placeholders:
  {src} {ref} {out} {similarity}. Example:
      MUSEGO_CLONE_CMD="python /opt/seed-vc/inference.py --source {src} --target {ref} --output {out}"
* Built-in 'lite' engine: long-term spectral timbre matching + gentle formant tilt.
  It moves the *tone colour* of the source toward the reference. It is NOT a neural
  clone and will not reproduce a different speaker's identity.
"""
from __future__ import annotations

import os
import shlex
import subprocess

import numpy as np
from scipy import signal

import dsp


def engine_name() -> str:
    return "external" if os.environ.get("MUSEGO_CLONE_CMD") else "lite"


def _ltas(x, sr, n=4096):
    f, t, Z = signal.stft(x if x.ndim == 1 else dsp.mono(x), sr, nperseg=n, noverlap=n // 2)
    mag = np.abs(Z)
    e = mag.sum(0)
    active = e > np.quantile(e, 0.4)          # ignore silence
    return f, np.sqrt((mag[:, active] ** 2).mean(1)) + 1e-9


def _lite(src, ref, sr, similarity):
    f, a = _ltas(src, sr)
    _, b = _ltas(ref, sr)
    curve = 20 * np.log10(b / a)
    curve = np.convolve(curve, np.ones(41) / 41, mode="same")     # smooth to keep it musical
    curve = np.clip(curve, -12, 12) * similarity
    curve[f < 70] = 0
    n = 4096
    _, _, Z = signal.stft(src, sr, nperseg=n, noverlap=n // 2)
    Z = Z * (10 ** (curve / 20))[None, :, None] if Z.ndim == 3 else Z * (10 ** (curve / 20))[:, None]
    _, y = signal.istft(Z, sr, nperseg=n, noverlap=n // 2)
    y = y[..., : src.shape[-1]]
    return y.astype(np.float32)


def clone(src_path, ref_path, out_base, similarity, fmt, progress):
    audio, sr = dsp.load_audio(src_path, target_sr=44100)
    cmd = os.environ.get("MUSEGO_CLONE_CMD")
    if cmd:
        progress(0.2, "Running external voice-conversion engine")
        out_wav = out_base + "_ext.wav"
        parts = [p.format(src=src_path, ref=ref_path, out=out_wav, similarity=similarity) for p in shlex.split(cmd)]
        r = subprocess.run(parts, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out_wav):
            raise RuntimeError("Voice engine failed: " + r.stderr[-300:])
        y, sr = dsp.load_audio(out_wav)
        return dsp.save_audio(out_base, y, sr, fmt), "external"
    progress(0.3, "Matching vocal timbre to the reference voice")
    ref, _ = dsp.load_audio(ref_path, target_sr=sr)
    y = np.stack([_lite(c, ref, sr, similarity) for c in audio])
    return dsp.save_audio(out_base, y, sr, fmt), "lite"
