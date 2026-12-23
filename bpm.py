"""bpm.py — BPM 检测（Python 版，移植自 TimingAnalyz 的 C# 算法）。

原始算法来自 https://github.com/TheOsch/naudio-bpm 的 BpmDetectHelper：
1. 解码为原始声道数/采样率的 float32 交织样本；
2. 依次经过 150 Hz 低通与 100 Hz 高通（RBJ biquad，Q = 1）；
3. 每 0.5 秒切一段，取段内“最响”的样本作为一个峰；
4. 峰按音量降序取最响的一半，再按位置升序排序；
5. 对每个峰与其后最多 9 个峰计算间隔并换算 BPM，
   通过倍增/减半收敛到 [90, 180]，四舍五入后统计出现次数；
6. 按 count 降序返回前 5 组 (tempo, count)。

本模块只依赖 numpy 与项目自带的 ffmpeg/ffprobe，不再调用外部 exe。
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

import analyzer


# ---------------------------------------------------------------------------
# 解码
# ---------------------------------------------------------------------------

def _decode_audio_detailed(
    path: Path,
) -> tuple[tuple[np.ndarray, int, int] | None, str | None, str]:
    """用 ffmpeg 解码为与源一致的声道数、采样率的 float32 交织样本。

    返回 (decoded, error_code, detail)；成功时 error_code 为 None。
    """
    try:
        info = analyzer.probe_media(path)
    except Exception as exc:  # noqa: BLE001
        return None, "probe", str(exc) or exc.__class__.__name__
    try:
        ffmpeg = analyzer.ffmpeg_path()
    except Exception as exc:  # noqa: BLE001
        return None, "ffmpeg", str(exc) or exc.__class__.__name__
    cmd = [
        ffmpeg, "-v", "error", "-nostdin",
        "-i", str(path), "-map", "0:a:0", "-f", "f32le", "-",
    ]
    try:
        cp = subprocess.run(cmd, capture_output=True,
                            creationflags=analyzer._no_window_flag())
    except OSError as exc:
        return None, "ffmpeg", str(exc) or exc.__class__.__name__
    if cp.returncode != 0 or not cp.stdout:
        err = (cp.stderr or b"").decode("utf-8", errors="replace").strip()
        if len(err) > 400:
            err = err[-400:]
        detail = err or f"ffmpeg exit code {cp.returncode}"
        return None, "decode", detail
    raw = np.frombuffer(cp.stdout, dtype="<f4")
    channels = max(1, int(info.channels))
    frames = raw.size // channels
    if frames <= 0:
        return None, "empty", ""
    return (raw[:frames * channels], int(info.sample_rate), channels), None, ""


def _decode_audio(path: Path) -> tuple[np.ndarray, int, int] | None:
    """用 ffmpeg 解码为与源一致的声道数、采样率的 float32 交织样本。"""
    decoded, _code, _detail = _decode_audio_detailed(path)
    return decoded


# ---------------------------------------------------------------------------
# BiQuad 滤波（等价于 NAudio.Dsp.BiQuadFilter）
# ---------------------------------------------------------------------------

def _biquad_coeffs(kind: str, sample_rate: float, cutoff: float,
                   q: float = 1.0) -> tuple[float, float, float, float, float]:
    """返回归一化后的 (b0, b1, b2, a1, a2)（a0 = 1）。"""
    w0 = 2.0 * math.pi * cutoff / sample_rate
    cosw0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    if kind == "lowpass":
        b0 = (1.0 - cosw0) / 2.0
        b1 = 1.0 - cosw0
        b2 = (1.0 - cosw0) / 2.0
    else:  # highpass
        b0 = (1.0 + cosw0) / 2.0
        b1 = -(1.0 + cosw0)
        b2 = (1.0 + cosw0) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cosw0
    a2 = 1.0 - alpha
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def _impulse_response(coeffs, n_max: int) -> np.ndarray:
    """计算 biquad 零初始状态的冲激响应，截断到衰减至 1e-12 以下。"""
    b0, b1, b2, a1, a2 = coeffs
    r = math.sqrt(abs(a2))
    if 0.0 < r < 1.0:
        n_ir = int(math.ceil(math.log(1e-12) / math.log(r))) + 16
    else:
        n_ir = min(n_max, 1 << 16)
    n_ir = max(1, min(n_ir, n_max))

    h = np.empty(n_ir, dtype=np.float64)
    h[0] = b0
    if n_ir > 1:
        h[1] = b1 - a1 * h[0]
    if n_ir > 2:
        h[2] = b2 - a1 * h[1] - a2 * h[0]
    for k in range(3, n_ir):
        h[k] = -a1 * h[k - 1] - a2 * h[k - 2]
    return h


def _fft_convolve(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """与冲激响应 h 做卷积，返回与 x 等长的 float32 结果。

    用分块 FFT（overlap-add）实现，避免逐样本 Python 循环；
    数值上等价于 NAudio BiQuadFilter.Transform 的直接 I 型递推。
    """
    n = x.size
    m = h.size
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    if m == 1:
        return (x.astype(np.float64) * h[0]).astype(np.float32)

    block = 1 << 16
    nfft = 1 << (block + m - 2).bit_length()
    h_f = np.fft.rfft(h, nfft)
    out = np.zeros(n, dtype=np.float64)
    for pos in range(0, n, block):
        chunk = x[pos:pos + block].astype(np.float64)
        clen = chunk.size
        y = np.fft.irfft(np.fft.rfft(chunk, nfft) * h_f, nfft)
        end = min(n, pos + clen + m - 1)
        out[pos:end] += y[:end - pos]
    return out.astype(np.float32)


def _biquad_filter(x: np.ndarray, coeffs) -> np.ndarray:
    """对一维序列执行零初始状态的 biquad 滤波。"""
    return _fft_convolve(x, _impulse_response(coeffs, x.size))


# ---------------------------------------------------------------------------
# BPM 分析
# ---------------------------------------------------------------------------

def _round_tempo(tempo: np.float32) -> int:
    """与 C# (short)Math.Round(tempo) 一致：银行家舍入。"""
    return int(round(float(tempo)))


def _analyze_decoded(decoded: tuple[np.ndarray, int, int]) -> list[tuple[int, int]]:
    """对已解码的 (raw, sample_rate, channels) 执行 BPM 分组统计。"""
    raw, sample_rate, channels = decoded
    frames_total = raw.size // channels
    n_seq = frames_total * channels
    if frames_total <= 0:
        return []

    # 与 C# 原版一致的顺序：按声道依次送入滤波器，且各声道共享同一个滤波器状态。
    # 两级 biquad 级联等价于与 h_lp * h_hp 做一次卷积（LTI、零初始状态）。
    low_pass = _biquad_coeffs("lowpass", sample_rate, 150.0)
    high_pass = _biquad_coeffs("highpass", sample_rate, 100.0)
    h = np.convolve(_impulse_response(low_pass, n_seq),
                    _impulse_response(high_pass, n_seq))
    seq = np.empty(n_seq, dtype=np.float32)
    for ch in range(channels):
        seq[ch * frames_total:(ch + 1) * frames_total] = raw[ch::channels]
    del raw, decoded
    seq = _fft_convolve(seq, h)
    samples = np.empty_like(seq)
    for ch in range(channels):
        samples[ch::channels] = seq[ch * frames_total:(ch + 1) * frames_total]
    del seq

    # FillPeaks：每 0.5s 一段（partSize = sampleRate / 2），取段内最响的帧。
    part_size = sample_rate // 2
    if part_size <= 0:
        return []
    parts = frames_total // part_size
    if parts <= 0:
        return []

    frame_samples = samples[:parts * part_size * channels].reshape(
        parts, part_size, channels)
    # 每帧音量 = 各声道样本的最大值，且不小于 0（对应 C# vol 初始为 0f）
    frame_vol = frame_samples.max(axis=2)
    np.maximum(frame_vol, 0.0, out=frame_vol)
    loudest_j = frame_vol.argmax(axis=1)
    loudest_vol = frame_vol[np.arange(parts), loudest_j]
    positions = np.arange(parts, dtype=np.int64) * part_size + loudest_j

    # 按音量降序取最响的一半，再按位置升序
    keep = parts // 2
    if keep <= 0:
        return []
    order_by_vol = np.argsort(-loudest_vol, kind="stable")
    chosen = np.sort(positions[order_by_vol[:keep]])

    # GetIntervals：相邻（最多跨 9 个）峰间隔换算 BPM，收敛到 [90, 180]
    counts: dict[int, int] = {}
    n_peaks = chosen.size
    sr_f = np.float32(sample_rate)
    f60 = np.float32(60.0)
    f90 = np.float32(90.0)
    f180 = np.float32(180.0)
    f2 = np.float32(2.0)
    for index in range(n_peaks):
        p0 = int(chosen[index])
        for i in range(1, min(10, n_peaks - index)):
            interval = int(chosen[index + i]) - p0
            tempo = f60 * sr_f / np.float32(interval)
            while tempo < f90:
                tempo = np.float32(tempo * f2)
            while tempo > f180:
                tempo = np.float32(tempo / f2)
            tempo_int = _round_tempo(tempo)
            counts[tempo_int] = counts.get(tempo_int, 0) + 1

    groups = sorted(counts.items(), key=lambda kv: -kv[1])[:5]
    return [(int(tempo), int(count)) for tempo, count in groups]


def analyze_bpm(path: Path) -> list[tuple[int, int]] | None:
    """分析音频 BPM，返回按 count 降序的 top 5 (tempo, count)。

    文件不存在或解码失败返回 None；无法得出结果（如音频过短）返回 []。
    """
    path = Path(path)
    if not path.is_file():
        return None
    decoded = _decode_audio(path)
    if decoded is None:
        return None
    return _analyze_decoded(decoded)


def analyze_bpm_detailed(path: Path) -> tuple[list[tuple[int, int]] | None, str | None, str]:
    """带失败原因的分析接口，供界面显示错误提示。

    返回 (groups, error_code, detail)：
    - 成功：groups 为非空列表，error_code / detail 为空；
    - 无法得出分组：groups 为 []，error_code 为 "too_short"；
    - 失败：groups 为 None，error_code 标明失败类型，detail 为技术细节。
    """
    path = Path(path)
    if not path.is_file():
        return None, "missing", ""
    decoded, code, detail = _decode_audio_detailed(path)
    if decoded is None:
        return None, code or "decode", detail
    groups = _analyze_decoded(decoded)
    if not groups:
        return [], "too_short", ""
    return groups, None, ""
