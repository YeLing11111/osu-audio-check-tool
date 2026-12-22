"""analyzer.py — FFprobe 探测、平均码率测量、频谱与升频判定。

本模块不依赖其他业务模块，也不依赖 tkinter。所有媒体操作通过外部 ffmpeg/ffprobe 完成。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

import numpy as np

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# 视为无损的编码（其余一律按有损处理，保守）
LOSSLESS_CODECS = {
    "flac", "alac", "wavpack", "ape", "tta", "tak",
    "mlp", "truehd", "shorten", "als", "dst",
}

# 升频/频谱分析相关阈值（可随样本校准，但不得改变判定分档语义）
SPECTRUM_NFFT_MIN = 8192
SPECTRUM_NFFT_MAX = 65536
SPECTRUM_HOP_RATIO = 2          # hop = n_fft / 2
SPECTRUM_SILENCE_DBFS = -60.0   # 低于该 RMS 的帧视为静音
SPECTRUM_PERCENTILE = 90.0      # 每 bin 取该百分位
SPECTRUM_CUTOFF_DB = -85.0      # 相对峰值 dB 门限
SPECTRUM_OCTAVE_SMOOTH = 1 / 12  # 平滑半宽（±1/12 倍频程 → 总宽 1/6）
SPECTRUM_BAND_OCTAVE = 1 / 6    # 活跃频带最小宽度（倍频程）
SEGMENT_SECONDS = 20.0
SEGMENT_POSITIONS = (0.2, 0.5, 0.8)
FULL_DECODE_MAX_SECONDS = 60.0

SUSPECT_44_MAX_HZ = 23000.0
SUSPECT_48_MAX_HZ = 25500.0
NO_EVIDENCE_NYQUIST_RATIO = 0.80
MAX_SAMPLE_RATE = 48000

# 界面频谱曲线最多点数
SPECTRUM_CURVE_POINTS = 2000


class AudioError(Exception):
    """媒体读取/处理失败的统一异常。"""


def round_half_up(x: float) -> int:
    """四舍五入到整数（正值场景）。"""
    if x < 0:
        return -round_half_up(-x)
    return math.floor(x + 0.5)


# ---------------------------------------------------------------------------
# FFmpeg/FFprobe 定位
# ---------------------------------------------------------------------------

def find_tool(name: str) -> str:
    """按文档顺序定位 ffmpeg/ffprobe：环境变量 → 打包 bin/ → PATH。"""
    env_dir = os.environ.get("AUDIO_TOOL_FFMPEG_DIR")
    candidates: list[Path] = []
    if env_dir:
        candidates.append(Path(env_dir) / name)

    # 打包 bin/（PyInstaller onefile 时为 sys._MEIPASS/bin）
    for base in (getattr(sys, "_MEIPASS", None), Path(__file__).resolve().parent,
                 Path(sys.executable).resolve().parent):
        if base:
            candidates.append(Path(base) / "bin" / name)

    if os.name == "nt":
        exe_name = name + ".exe"
    else:
        exe_name = name

    for cand in candidates:
        p = cand if cand.name == exe_name else cand.with_name(exe_name)
        if p.is_file():
            return str(p)

    found = shutil.which(name)
    if not found:
        raise AudioError(f"找不到 {name}，请安装 FFmpeg 或设置 AUDIO_TOOL_FFMPEG_DIR。")
    return found


def ffmpeg_path() -> str:
    return find_tool("ffmpeg")


def ffprobe_path() -> str:
    return find_tool("ffprobe")


def _no_window_flag() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def check_encoders() -> tuple[bool, list[str]]:
    """检查 libmp3lame / libvorbis 编码器是否可用。返回 (ok, 缺失列表)。"""
    try:
        cp = subprocess.run(
            [ffmpeg_path(), "-hide_banner", "-encoders"],
            capture_output=True, creationflags=_no_window_flag(),
        )
        text = cp.stdout.decode("utf-8", errors="replace")
    except Exception:
        return False, ["ffmpeg"]
    missing = []
    for enc in ("libmp3lame", "libvorbis"):
        if enc not in text:
            missing.append(enc)
    return (len(missing) == 0), missing


def _run_ffprobe(args: list[str]) -> subprocess.CompletedProcess:
    cp = subprocess.run(
        [ffprobe_path(), "-v", "error", *args],
        capture_output=True, creationflags=_no_window_flag(),
    )
    return cp


# ---------------------------------------------------------------------------
# 探测
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MediaInfo:
    path: Path
    size_bytes: int
    duration_sec: float
    container: str
    codec: str
    sample_rate: int
    channels: int
    bit_depth: Optional[int]
    lossless: bool
    avg_bitrate_kbps: float
    avg_bitrate_kbps_int: int


def measure_avg_bitrate_kbps(path: Path, duration_sec: float) -> float:
    """实际音频平均码率 = 音频包总字节 × 8 ÷ 时长 ÷ 1000，不计非音频开销。"""
    cp = _run_ffprobe([
        "-select_streams", "a:0",
        "-show_entries", "packet=size",
        "-of", "csv=p=0",
        str(path),
    ])
    if cp.returncode != 0:
        raise AudioError(_stderr_tail(cp))
    text = cp.stdout.decode("utf-8", errors="replace")
    total = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            total += int(line)
        except ValueError:
            continue
    if total <= 0:
        raise AudioError("无法读取音频包大小（可能没有音频流）。")
    return (total * 8) / duration_sec / 1000.0


def _stderr_tail(cp: subprocess.CompletedProcess, limit: int = 500) -> str:
    err = (cp.stderr or b"").decode("utf-8", errors="replace").strip()
    if not err:
        err = (cp.stdout or b"").decode("utf-8", errors="replace").strip()
    if len(err) > limit:
        err = err[-limit:]
    return err or "（无输出）"


def probe_media(path: Path) -> MediaInfo:
    cp = _run_ffprobe([
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(path),
    ])
    if cp.returncode != 0:
        raise AudioError(f"无法读取媒体信息：{_stderr_tail(cp)}")
    try:
        data = json.loads(cp.stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise AudioError(f"ffprobe 输出解析失败：{exc}")

    streams = data.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise AudioError("文件中没有音频流。")

    fmt = data.get("format", {})
    container = fmt.get("format_name", "")
    codec = audio.get("codec_name", "")

    duration: Optional[float] = None
    for src in (fmt.get("duration"), audio.get("duration")):
        try:
            v = float(src)
            if v and v > 0:
                duration = v
                break
        except (TypeError, ValueError):
            continue
    if duration is None:
        raise AudioError("无法确定播放时长。")

    try:
        sample_rate = int(audio.get("sample_rate", 0))
        channels = int(audio.get("channels", 0))
    except (TypeError, ValueError):
        raise AudioError("无法解析采样率/声道数。")
    if sample_rate <= 0 or channels <= 0:
        raise AudioError("采样率或声道数无效。")

    bit_depth: Optional[int] = None
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        try:
            v = int(audio.get(key, 0))
        except (TypeError, ValueError):
            v = 0
        if v and v > 0:
            bit_depth = v
            break

    lossless = codec in LOSSLESS_CODECS or codec.startswith("pcm_")

    avg = measure_avg_bitrate_kbps(path, duration)

    return MediaInfo(
        path=path,
        size_bytes=Path(path).stat().st_size,
        duration_sec=duration,
        container=container,
        codec=codec,
        sample_rate=sample_rate,
        channels=channels,
        bit_depth=bit_depth,
        lossless=lossless,
        avg_bitrate_kbps=avg,
        avg_bitrate_kbps_int=round_half_up(avg),
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# 升频/频谱分析
# ---------------------------------------------------------------------------

class UpsampleVerdict(str, Enum):
    STANDARD_RATE = "STANDARD_RATE"
    SUSPECTED_44_OR_LOWER = "SUSPECTED_44_OR_LOWER"
    SUSPECTED_48 = "SUSPECTED_48"
    NO_EVIDENCE = "NO_EVIDENCE"
    UNCERTAIN = "UNCERTAIN"


@dataclass
class SpectrumResult:
    cutoff_khz: Optional[float]
    verdict: UpsampleVerdict
    summary: str
    freq_hz: np.ndarray
    level_db: np.ndarray
    analyzed_seconds: float


def _next_pow2(x: float) -> int:
    if x <= 1:
        return 1
    return 1 << (int(x) - 1).bit_length()


def _decode_pcm(path: Path, sample_rate: int, duration_sec: float) -> tuple[np.ndarray, float]:
    """把音频按源采样率解码为单声道 float32，返回 (样本, 实际分析秒数)。"""
    segments: list[np.ndarray] = []

    def decode_segment(start: float, length: float) -> np.ndarray:
        args: list[str] = []
        if length < duration_sec:
            args += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}"]
        cmd = [ffmpeg_path(), "-v", "error", "-nostdin", *args,
               "-i", str(path), "-map", "0:a:0", "-ac", "1", "-f", "f32le", "-"]
        cp = subprocess.run(cmd, capture_output=True, creationflags=_no_window_flag())
        if cp.returncode != 0:
            raise AudioError(f"解码失败：{_stderr_tail(cp)}")
        return np.frombuffer(cp.stdout, dtype="<f4").astype(np.float32)

    if duration_sec <= FULL_DECODE_MAX_SECONDS:
        seg = decode_segment(0.0, duration_sec)
        if seg.size:
            segments.append(seg)
    else:
        for pos in SEGMENT_POSITIONS:
            start = max(0.0, duration_sec * pos)
            seg = decode_segment(start, SEGMENT_SECONDS)
            if seg.size:
                segments.append(seg)

    if not segments:
        return np.empty(0, dtype=np.float32), 0.0

    samples = np.concatenate(segments) if len(segments) > 1 else segments[0]
    return samples, float(samples.size) / float(sample_rate)


def analyze_upsampling(path: Path, info: Optional[MediaInfo] = None) -> SpectrumResult:
    if info is None:
        info = probe_media(path)
    sample_rate = info.sample_rate
    nyquist_hz = sample_rate / 2.0

    def uncertain(summary: str) -> SpectrumResult:
        return SpectrumResult(
            cutoff_khz=None, verdict=UpsampleVerdict.UNCERTAIN,
            summary=summary,
            freq_hz=np.empty(0), level_db=np.empty(0), analyzed_seconds=0.0,
        )

    try:
        samples, analyzed_seconds = _decode_pcm(path, sample_rate, info.duration_sec)
    except AudioError as exc:
        return uncertain(f"无法分析：{exc}")

    n_fft = min(SPECTRUM_NFFT_MAX, max(SPECTRUM_NFFT_MIN, _next_pow2(sample_rate / 6.0)))
    hop = n_fft // SPECTRUM_HOP_RATIO

    n_frames = (samples.size - n_fft) // hop + 1
    if n_frames < 2:
        return uncertain("无法分析：音频过短或近乎静音")

    window = np.hanning(n_fft).astype(np.float32)
    silence_amp = 10.0 ** (SPECTRUM_SILENCE_DBFS / 20.0)

    nbins = n_fft // 2 + 1
    powers: list[np.ndarray] = []

    for i in range(n_frames):
        frame = samples[i * hop: i * hop + n_fft]
        rms = float(np.sqrt(np.mean(frame * frame)))
        if rms < silence_amp:
            continue
        xw = frame * window
        spec = np.fft.rfft(xw)
        p = (spec.real * spec.real + spec.imag * spec.imag).astype(np.float32)
        powers.append(p)

    if not powers:
        return uncertain("无法分析：音频过短或近乎静音")

    psd = np.percentile(np.stack(powers, axis=0), SPECTRUM_PERCENTILE, axis=0).astype(np.float64)
    psd = _smooth_octave(psd)
    peak = float(psd.max())
    if peak <= 0:
        return uncertain("无法分析：音频过短或近乎静音")
    level_db = 10.0 * np.log10(psd / peak)

    bin_hz = sample_rate / float(n_fft)
    freq = np.arange(nbins) * bin_hz

    cutoff_hz = _find_cutoff(freq, level_db)
    if cutoff_hz is None:
        return uncertain("无法分析：音频过短或近乎静音")

    cutoff_khz = cutoff_hz / 1000.0

    # 判定分档
    if sample_rate <= MAX_SAMPLE_RATE:
        verdict = UpsampleVerdict.STANDARD_RATE
        summary = "标准采样率（≤48 kHz），不涉及采样率升频"
    elif cutoff_hz <= SUSPECT_44_MAX_HZ:
        verdict = UpsampleVerdict.SUSPECTED_44_OR_LOWER
        summary = f"高度疑似由 44.1 kHz 或更低规格升频（实测带宽约 {cutoff_khz:.1f} kHz）"
    elif cutoff_hz <= SUSPECT_48_MAX_HZ:
        verdict = UpsampleVerdict.SUSPECTED_48
        summary = f"疑似由 48 kHz 来源升频（实测带宽约 {cutoff_khz:.1f} kHz）"
    elif cutoff_hz >= NO_EVIDENCE_NYQUIST_RATIO * nyquist_hz:
        verdict = UpsampleVerdict.NO_EVIDENCE
        summary = f"未发现明显升频迹象（高频能量延伸至约 {cutoff_khz:.1f} kHz）"
    else:
        verdict = UpsampleVerdict.UNCERTAIN
        summary = f"无法确定（实测带宽约 {cutoff_khz:.1f} kHz，明显高于 24 kHz 但未接近声明带宽）"

    # 下采样曲线供界面绘制
    step = max(1, int(math.ceil(nbins / SPECTRUM_CURVE_POINTS)))
    freq_curve = freq[::step]
    level_curve = np.maximum(level_db[::step], -100.0)

    return SpectrumResult(
        cutoff_khz=round(cutoff_khz, 1),
        verdict=verdict,
        summary=summary,
        freq_hz=freq_curve,
        level_db=level_curve,
        analyzed_seconds=analyzed_seconds,
    )


def _smooth_octave(psd: np.ndarray) -> np.ndarray:
    """对线性功率谱做约 1/6 倍频程（±1/12）平滑，返回同形状数组。"""
    n = psd.size
    if n <= 1:
        return psd.copy()
    q = 2.0 ** SPECTRUM_OCTAVE_SMOOTH
    cum = np.concatenate(([0.0], np.cumsum(psd)))
    out = np.empty_like(psd)
    for i in range(n):
        lo = max(0, int(math.floor(i / q)))
        hi = min(n - 1, int(math.ceil(i * q)))
        out[i] = (cum[hi + 1] - cum[lo]) / float(hi - lo + 1)
    return out


def _find_cutoff(freq: np.ndarray, level_db: np.ndarray) -> Optional[float]:
    """返回满足“活跃频带宽度 ≥ 1/6 倍频程”的最高频率（Hz）；找不到返回 None。"""
    active = level_db >= SPECTRUM_CUTOFF_DB
    min_octave = SPECTRUM_BAND_OCTAVE
    best_hz: Optional[float] = None

    i = 0
    n = freq.size
    while i < n:
        if not active[i]:
            i += 1
            continue
        start = i
        while i < n and active[i]:
            i += 1
        end = i - 1
        # 计算该连续活跃频带宽度（倍频程）
        f_lo = freq[start] if start > 0 else freq[1] if n > 1 else freq[start]
        f_hi = freq[end]
        if f_lo > 0 and f_hi > 0 and f_hi > f_lo:
            width = math.log2(f_hi / f_lo)
            if width >= min_octave:
                if best_hz is None or f_hi > best_hz:
                    best_hz = float(f_hi)
    return best_hz
