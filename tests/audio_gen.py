"""audio_gen.py — 测试用音频生成工具（NumPy + 标准库 wave + FFmpeg）。"""

from __future__ import annotations

import os
import subprocess
import wave
from pathlib import Path

import numpy as np

import analyzer


def ffmpeg() -> str:
    return analyzer.find_tool("ffmpeg")


def run_ffmpeg(args: list[str]) -> None:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    cp = subprocess.run(
        [ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *args],
        capture_output=True, creationflags=flags,
    )
    if cp.returncode != 0:
        raise RuntimeError((cp.stderr or b"").decode("utf-8", errors="replace"))


def write_wav(path: Path, sr: int, data) -> Path:
    data = np.asarray(data, dtype=np.float64)
    data = np.clip(data, -1.0, 1.0)
    pcm = (data * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def sine(n: int, sr: int, freq: float = 440.0):
    t = np.arange(n) / sr
    return 0.5 * np.sin(2 * np.pi * freq * t)


def noise(n: int, seed: int = 0):
    return np.random.default_rng(seed).standard_normal(n)


def bandlimited(n: int, sr: int, cutoff: float, seed: int = 0):
    """带限白噪声，带平滑过渡，高频能量止于 cutoff 附近。"""
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    lo, hi = cutoff * 0.95, cutoff * 1.05
    gain = np.ones_like(freqs)
    zone = (freqs > lo) & (freqs < hi)
    gain[zone] = 0.5 + 0.5 * np.cos(np.pi * (freqs[zone] - lo) / (hi - lo))
    gain[freqs >= hi] = 0.0
    spec *= gain
    y = np.fft.irfft(spec, n)
    m = float(np.max(np.abs(y)))
    return (y / m * 0.9) if m > 0 else y


def silence(n: int):
    return np.zeros(n)


def make_mp3(tmp: Path, sr: int, kbps: int, seconds: float = 12.0,
             name: str = "a.mp3", kind: str = "noise", seed: int = 0) -> Path:
    src = tmp / "src.wav"
    n = int(sr * seconds)
    if kind == "sine":
        data = sine(n, sr)
    else:
        data = noise(n, seed)
    write_wav(src, sr, data)
    out = tmp / name
    run_ffmpeg(["-i", str(src), "-map", "0:a:0", "-c:a", "libmp3lame",
                "-b:a", f"{kbps}k", "-ar", str(sr), str(out)])
    return out


def make_ogg(tmp: Path, sr: int, kbps: int | None = None, q: int | None = None,
             seconds: float = 12.0, name: str = "a.ogg", codec: str = "libvorbis",
             seed: int = 0) -> Path:
    src = tmp / "src.wav"
    n = int(sr * seconds)
    write_wav(src, sr, noise(n, seed))
    out = tmp / name
    args = ["-i", str(src), "-map", "0:a:0", "-c:a", codec]
    if kbps is not None:
        args += ["-b:a", f"{kbps}k"]
    if q is not None:
        args += ["-q:a", str(q)]
    args += ["-ar", str(sr), str(out)]
    run_ffmpeg(args)
    return out


def make_wav(tmp: Path, sr: int, cutoff: float | None, seconds: float = 4.0,
             name: str = "b.wav", seed: int = 0) -> Path:
    n = int(sr * seconds)
    if cutoff is None:
        data = silence(n)
    else:
        data = bandlimited(n, sr, cutoff, seed)
    return write_wav(tmp / name, sr, data)
