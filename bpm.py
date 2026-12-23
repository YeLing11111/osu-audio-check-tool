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


# 时间线 / offset 检测参数
TRANSITION_WINDOW_SEC = 12.0     # 局部 BPM 统计窗口
TRANSITION_HOP_SEC = 1.0         # 窗口步进
TRANSITION_MIN_STABLE = 4        # 连续多少个窗口（约 4 秒）才认定 BPM 稳定
TRANSITION_TEMPO_TOLERANCE = 2   # 局部 BPM 合并容差（避免 133/134 抖动误报）


def _filter_samples(
    decoded: tuple[np.ndarray, int, int],
) -> tuple[np.ndarray, int, int, int] | None:
    """按原算法对整首音频做低通+高通滤波，返回交织后的样本。"""
    raw, sample_rate, channels = decoded
    frames_total = raw.size // channels
    n_seq = frames_total * channels
    if frames_total <= 0:
        return None

    # 与 C# 原版一致的顺序：按声道依次送入滤波器，且各声道共享同一个滤波器状态。
    # 两级 biquad 级联等价于与 h_lp * h_hp 做一次卷积（LTI、零初始状态）。
    low_pass = _biquad_coeffs("lowpass", sample_rate, 150.0)
    high_pass = _biquad_coeffs("highpass", sample_rate, 100.0)
    h = np.convolve(_impulse_response(low_pass, n_seq),
                    _impulse_response(high_pass, n_seq))
    seq = np.empty(n_seq, dtype=np.float32)
    for ch in range(channels):
        seq[ch * frames_total:(ch + 1) * frames_total] = raw[ch::channels]
    del raw
    seq = _fft_convolve(seq, h)
    samples = np.empty_like(seq)
    for ch in range(channels):
        samples[ch::channels] = seq[ch * frames_total:(ch + 1) * frames_total]
    del seq
    return samples, int(sample_rate), int(channels), int(frames_total)


def _extract_peaks(samples: np.ndarray, sample_rate: int, channels: int,
                   frames_total: int) -> tuple[np.ndarray, np.ndarray, int] | None:
    """FillPeaks：每 0.5s 一段（partSize = sampleRate / 2），取段内最响的帧。"""
    part_size = sample_rate // 2
    if part_size <= 0:
        return None
    parts = frames_total // part_size
    if parts <= 0:
        return None
    frame_samples = samples[:parts * part_size * channels].reshape(
        parts, part_size, channels)
    # 每帧音量 = 各声道样本的最大值，且不小于 0（对应 C# vol 初始为 0f）
    frame_vol = frame_samples.max(axis=2)
    np.maximum(frame_vol, 0.0, out=frame_vol)
    loudest_j = frame_vol.argmax(axis=1)
    loudest_vol = frame_vol[np.arange(parts), loudest_j]
    positions = np.arange(parts, dtype=np.int64) * part_size + loudest_j
    return positions, loudest_vol, part_size


def _select_loudest_half(positions: np.ndarray, volumes: np.ndarray) -> np.ndarray:
    """按音量降序取最响的一半，再按位置升序。"""
    keep = positions.size // 2
    if keep <= 0:
        return positions[:0]
    order_by_vol = np.argsort(-volumes, kind="stable")
    return np.sort(positions[order_by_vol[:keep]])


def _count_groups(chosen: np.ndarray, sample_rate: int) -> list[tuple[int, int]]:
    """GetIntervals：相邻（最多跨 9 个）峰间隔换算 BPM，收敛到 [90, 180]。"""
    if chosen.size < 2:
        return []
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


def _analyze_peaks(positions: np.ndarray, volumes: np.ndarray,
                   sample_rate: int) -> list[tuple[int, int]]:
    return _count_groups(_select_loudest_half(positions, volumes), sample_rate)


def _analyze_decoded(decoded: tuple[np.ndarray, int, int]) -> list[tuple[int, int]]:
    """对已解码的 (raw, sample_rate, channels) 执行 BPM 分组统计。"""
    filtered = _filter_samples(decoded)
    if filtered is None:
        return []
    samples, sample_rate, channels, frames_total = filtered
    peaks = _extract_peaks(samples, sample_rate, channels, frames_total)
    if peaks is None:
        return []
    positions, volumes, _part_size = peaks
    return _analyze_peaks(positions, volumes, sample_rate)


# ---------------------------------------------------------------------------
# BPM 变化点（offset）检测
# ---------------------------------------------------------------------------

def _run_representative(records: list[tuple[float, int, int]]) -> int:
    """取一个窗口段中出现次数最多的 BPM（并列时取最早出现的）。"""
    counts: dict[int, int] = {}
    order: list[int] = []
    for _center, tempo, _count in records:
        if tempo not in counts:
            order.append(tempo)
            counts[tempo] = 0
        counts[tempo] += 1
    return max(order, key=lambda t: counts[t])


def _tempo_close(a: int, b: int) -> bool:
    return abs(a - b) <= TRANSITION_TEMPO_TOLERANCE


def _merge_short_runs(runs: list[dict], min_len: int) -> list[dict]:
    """把持续时间不足的 BPM 段并入相邻更接近的段，抑制瞬时抖动。"""
    changed = True
    while changed and len(runs) > 1:
        changed = False
        # 先合并相邻且容差内相同的段
        i = 0
        while i < len(runs) - 1:
            if _tempo_close(runs[i]["tempo"], runs[i + 1]["tempo"]):
                runs[i]["records"].extend(runs[i + 1]["records"])
                runs[i]["tempo"] = _run_representative(runs[i]["records"])
                del runs[i + 1]
                changed = True
            else:
                i += 1

        short_idx = next((i for i, r in enumerate(runs)
                          if len(r["records"]) < min_len), None)
        if short_idx is None:
            break
        i = short_idx
        target = 0 if i == len(runs) - 1 else (i - 1 if i > 0 else 0)
        if i == 0:
            target = 1
        elif i == len(runs) - 1:
            target = i - 1
        else:
            cur_t = runs[i]["tempo"]
            prev_t = runs[i - 1]["tempo"]
            next_t = runs[i + 1]["tempo"]
            target = i - 1 if abs(cur_t - prev_t) <= abs(cur_t - next_t) else i + 1
        if target < i:
            runs[target]["records"].extend(runs[i]["records"])
            runs[target]["tempo"] = _run_representative(runs[target]["records"])
            del runs[i]
        else:
            # target = i + 1：把短段放到后续段之前，保持时间顺序
            runs[target]["records"][:0] = runs[i]["records"]
            runs[target]["tempo"] = _run_representative(runs[target]["records"])
            del runs[i]
        changed = True

    for run in runs:
        run["tempo"] = _run_representative(run["records"])
    return runs


def _fold_tempo(tempo: float) -> int:
    while tempo < 90.0:
        tempo *= 2.0
    while tempo > 180.0:
        tempo *= 0.5
    return int(round(tempo))


def _gap_tempo_labels(positions: np.ndarray, sample_rate: int) -> list[int]:
    labels: list[int] = []
    for i in range(positions.size - 1):
        gap = int(positions[i + 1] - positions[i])
        if gap > 0:
            labels.append(_fold_tempo(60.0 * sample_rate / gap))
    return labels


def _window_dominant_tempo(positions: np.ndarray, sample_rate: int) -> int | None:
    """用窗口内相邻峰的间隔估算局部 BPM（对容差内的 BPM 聚类取主导值）。"""
    labels = _gap_tempo_labels(positions, sample_rate)
    if not labels:
        return None
    tol = TRANSITION_TEMPO_TOLERANCE
    best_score = -1
    best_key = 0
    best_cluster: list[int] = []
    for center in sorted(set(labels)):
        cluster = [lab for lab in labels if abs(lab - center) <= tol]
        score = len(cluster)
        # 并列时偏向较小 BPM（更接近该窗口前半段），避免边界前移
        if score > best_score or (score == best_score and center < best_key):
            best_score = score
            best_key = center
            best_cluster = cluster
    if not best_cluster:
        return None
    return int(round(sum(best_cluster) / len(best_cluster)))


def _refine_transition_frame(positions: np.ndarray, sample_rate: int,
                             coarse_frame: float, old_tempo: int,
                             new_tempo: int) -> int:
    """把滑动窗口估计的粗略变化时刻细化到附近节拍峰的毫秒级位置。"""
    radius = int(TRANSITION_WINDOW_SEC * 0.5 * sample_rate)
    lo = int(np.searchsorted(positions, coarse_frame - radius, side="left"))
    hi = int(np.searchsorted(positions, coarse_frame + radius, side="right"))
    if hi - lo < 4:
        return int(round(coarse_frame))
    region = positions[lo:hi]
    labels: list[int | None] = []
    for i in range(region.size - 1):
        gap = int(region[i + 1] - region[i])
        if gap <= 0:
            labels.append(None)
        else:
            labels.append(_fold_tempo(60.0 * sample_rate / gap))

    best_k: int | None = None
    best_score = -1
    tol = max(TRANSITION_TEMPO_TOLERANCE, 3)

    def matches(lab, tempo):
        return lab is not None and abs(lab - tempo) <= tol

    # 候选切分点 k：旧 BPM 段结束于 peak k-1，新 BPM 段从 peak k 开始
    for k in range(2, region.size - 1):
        left = labels[:k - 1]   # 不含跨边界 gap
        right = labels[k:]
        if not left or not right:
            continue
        score = 0
        for lab in left:
            if matches(lab, old_tempo):
                score += 1
        for lab in right:
            if matches(lab, new_tempo):
                score += 1
        # 越靠近切分点越应连续匹配旧/新 BPM，避免噪声峰值导致边界被拉偏
        for lab in reversed(left):
            if matches(lab, old_tempo):
                score += 1
            else:
                break
        for lab in right:
            if matches(lab, new_tempo):
                score += 1
            else:
                break
        if score > best_score:
            best_score = score
            best_k = k
    if best_k is None or best_score <= 0:
        return int(round(coarse_frame))
    return int(region[best_k])


def _detect_bpm_offsets(positions: np.ndarray, volumes: np.ndarray,
                        sample_rate: int, part_size: int,
                        frames_total: int,
                        groups: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """检测 BPM 变化点，返回 [(offset_ms, bpm), ...]。

    第一条固定为 (0, 起始 BPM)，之后按时间记录每次 BPM 变化的位置与对应 BPM。
    """
    if not groups:
        return []
    parts = positions.size
    if parts <= 2:
        return [(0, int(groups[0][0]))]

    duration_sec = frames_total / sample_rate if sample_rate > 0 else 0.0
    window_sec = min(TRANSITION_WINDOW_SEC, duration_sec)
    if window_sec < 4.0 or parts <= 4:
        return [(0, int(groups[0][0]))]

    parts_per_sec = sample_rate / part_size
    window_parts = max(2, int(round(window_sec * parts_per_sec)))
    hop_parts = max(1, int(round(TRANSITION_HOP_SEC * parts_per_sec)))
    if parts <= window_parts:
        return [(0, int(groups[0][0]))]

    records: list[tuple[float, int, int]] = []
    starts = list(range(0, parts - window_parts + 1, hop_parts))
    for start in starts:
        end = start + window_parts
        tempo = _window_dominant_tempo(positions[start:end], sample_rate)
        if tempo is None:
            continue
        center_frame = (start + end) * 0.5 * part_size
        records.append((center_frame / sample_rate, tempo, 0))
    if not records:
        return [(0, int(groups[0][0]))]

    runs: list[dict] = []
    for rec in records:
        if runs and _tempo_close(rec[1], runs[-1]["tempo"]):
            runs[-1]["records"].append(rec)
        else:
            runs.append({"tempo": rec[1], "records": [rec]})
    runs = _merge_short_runs(runs, TRANSITION_MIN_STABLE)
    if len(runs) == 1:
        return [(0, int(groups[0][0]))]

    offsets: list[tuple[int, int]] = [(0, int(runs[0]["tempo"]))]
    prev_ms = 0
    for j in range(1, len(runs)):
        old_t = runs[j - 1]["tempo"]
        new_t = runs[j]["tempo"]
        if _tempo_close(old_t, new_t):
            continue
        last_old_center = runs[j - 1]["records"][-1][0]
        first_new_center = runs[j]["records"][0][0]
        coarse_sec = (last_old_center + first_new_center) * 0.5
        refined_frame = _refine_transition_frame(
            positions, sample_rate, coarse_sec * sample_rate, old_t, new_t)
        offset_ms = int(round(refined_frame * 1000.0 / sample_rate))
        if offset_ms <= prev_ms:
            coarse_ms = int(round(coarse_sec * 1000.0))
            offset_ms = max(prev_ms + 1, coarse_ms)
        if offset_ms <= prev_ms:
            continue
        offsets.append((offset_ms, int(new_t)))
        prev_ms = offset_ms
    return offsets


def _analyze_decoded_full(
    decoded: tuple[np.ndarray, int, int],
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """返回 (top 5 分组, offset 时间线)。"""
    filtered = _filter_samples(decoded)
    if filtered is None:
        return [], []
    samples, sample_rate, channels, frames_total = filtered
    peaks = _extract_peaks(samples, sample_rate, channels, frames_total)
    if peaks is None:
        return [], []
    positions, volumes, part_size = peaks
    groups = _analyze_peaks(positions, volumes, sample_rate)
    if not groups:
        return [], []
    offsets = _detect_bpm_offsets(positions, volumes, sample_rate,
                                  part_size, frames_total, groups)
    return groups, offsets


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


def analyze_bpm_with_offsets(
    path: Path,
) -> tuple[list[tuple[int, int]] | None, list[tuple[int, int]],
           str | None, str]:
    """完整分析接口：返回 (top 5 分组, offset 列表, error_code, detail)。

    offset 列表元素为 (offset_ms, bpm)，第一条为 (0, 起始 BPM)。
    """
    path = Path(path)
    if not path.is_file():
        return None, [], "missing", ""
    decoded, code, detail = _decode_audio_detailed(path)
    if decoded is None:
        return None, [], code or "decode", detail
    groups, offsets = _analyze_decoded_full(decoded)
    if not groups:
        return [], [], "too_short", ""
    return groups, offsets, None, ""
