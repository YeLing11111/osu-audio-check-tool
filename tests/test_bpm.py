import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpm  # noqa: E402


def _click_track(sample_rate=44100, seconds=10.0, bpm_value=120, channels=1):
    """合成 120 BPM 的点击音轨，用于验证 BPM 分析主流程。"""
    n = int(sample_rate * seconds)
    x = np.zeros(n, dtype=np.float32)
    t = np.arange(int(sample_rate * 0.02)) / sample_rate
    burst = (np.sin(2 * np.pi * bpm_value * t) * np.exp(-t * 40)).astype(np.float32)
    interval = 60.0 / bpm_value
    k = 0
    while True:
        start = int(k * interval * sample_rate)
        if start + burst.size > n:
            break
        x[start:start + burst.size] += burst
        k += 1
    if channels == 1:
        return x
    out = np.empty(n * channels, dtype=np.float32)
    for c in range(channels):
        out[c::channels] = x * (1.0 - 0.2 * c)
    return out


def _make_file(tmp_path):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    return f


def test_biquad_coeffs_lowpass_highpass_sanity():
    lp = bpm._biquad_coeffs("lowpass", 44100, 150.0)
    hp = bpm._biquad_coeffs("highpass", 44100, 100.0)
    # 直流增益：低通 ≈ 1，高通 ≈ 0
    lp_dc = (lp[0] + lp[1] + lp[2]) / (1.0 + lp[3] + lp[4])
    hp_dc = (hp[0] + hp[1] + hp[2]) / (1.0 + hp[3] + hp[4])
    assert lp_dc == pytest.approx(1.0, abs=1e-6)
    assert hp_dc == pytest.approx(0.0, abs=1e-6)


def test_biquad_filter_matches_direct_recurrence():
    b0, b1, b2, a1, a2 = bpm._biquad_coeffs("lowpass", 44100, 150.0)
    x = np.sin(np.arange(2000) * 0.05).astype(np.float32)
    y_py = bpm._biquad_filter(x, (b0, b1, b2, a1, a2))

    x1 = x2 = y1 = y2 = 0.0
    direct = np.empty(x.size, dtype=np.float64)
    for i, xi in enumerate(x.astype(np.float64)):
        o = b0 * xi + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1 = x1, xi
        y2, y1 = y1, o
        direct[i] = o
    assert np.max(np.abs(y_py - direct)) < 1e-4


def test_analyze_bpm_click_track(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track()
    monkeypatch.setattr(bpm, "_decode_audio", lambda p: (raw, 44100, 1))
    res = bpm.analyze_bpm(f)
    assert res is not None
    assert res[0][0] == 120
    assert res[0][1] > 0
    assert len(res) <= 5
    counts = [c for _, c in res]
    assert counts == sorted(counts, reverse=True)


def test_analyze_bpm_stereo_click_track(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track(channels=2)
    monkeypatch.setattr(bpm, "_decode_audio", lambda p: (raw, 44100, 2))
    res = bpm.analyze_bpm(f)
    assert res is not None and res[0][0] == 120


def test_analyze_bpm_missing_file_returns_none():
    assert bpm.analyze_bpm(Path("X:/nope.mp3")) is None


def test_analyze_bpm_decode_failure_returns_none(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    monkeypatch.setattr(bpm, "_decode_audio", lambda p: None)
    assert bpm.analyze_bpm(f) is None


def test_analyze_bpm_short_audio_returns_empty(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = np.zeros(1000, dtype=np.float32)
    monkeypatch.setattr(bpm, "_decode_audio", lambda p: (raw, 44100, 1))
    assert bpm.analyze_bpm(f) == []


def test_analyze_bpm_tempo_stays_in_range(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track(seconds=30.0)
    monkeypatch.setattr(bpm, "_decode_audio", lambda p: (raw, 44100, 1))
    res = bpm.analyze_bpm(f)
    assert res is not None
    for tempo, _ in res:
        assert 90 <= tempo <= 180


def test_analyze_bpm_detailed_missing_file():
    groups, code, detail = bpm.analyze_bpm_detailed(Path("X:/nope.mp3"))
    assert groups is None and code == "missing" and detail == ""


def test_analyze_bpm_detailed_decode_failure(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: (None, "decode", "ffmpeg error"))
    groups, code, detail = bpm.analyze_bpm_detailed(f)
    assert groups is None and code == "decode" and detail == "ffmpeg error"


def test_analyze_bpm_detailed_short_audio(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = np.zeros(1000, dtype=np.float32)
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, code, detail = bpm.analyze_bpm_detailed(f)
    assert groups == [] and code == "too_short" and detail == ""


def test_analyze_bpm_detailed_success(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track()
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, code, detail = bpm.analyze_bpm_detailed(f)
    assert groups is not None and groups[0][0] == 120
    assert code is None and detail == ""


def _click_track_segments(segments, sample_rate=44100):
    """按 (bpm, 秒数) 拼接多段点击音轨，用于验证 BPM 变化点检测。"""
    parts = [_click_track(sample_rate, sec, bpm_value) for bpm_value, sec in segments]
    return np.concatenate(parts)


def test_analyze_bpm_with_offsets_constant_track(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track(seconds=24.0)
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(f)
    assert groups is not None and groups[0][0] == 120
    assert code is None and detail == ""
    # 没有 BPM 变化时只记录起始 BPM
    assert offsets == [(0, 120)]


def test_analyze_bpm_with_offsets_detects_change(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track_segments([(120, 12.0), (150, 12.0)])
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(f)
    assert code is None and groups
    assert offsets[0] == (0, 120)
    assert len(offsets) == 2
    offset_ms, tempo = offsets[1]
    assert tempo == 150
    assert isinstance(offset_ms, int)
    # 变化点应落在 12s 附近的一个节拍内（毫秒级吸附）
    assert 11500 <= offset_ms <= 12500
    assert offsets[0][0] < offset_ms


def test_analyze_bpm_with_offsets_multiple_changes(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track_segments([(120, 12.0), (150, 12.0), (100, 12.0)])
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(f)
    assert code is None and groups
    assert offsets[0] == (0, 120)
    assert [tempo for _ms, tempo in offsets[1:]] == [150, 100]
    for offset_ms, _tempo in offsets:
        assert isinstance(offset_ms, int) and offset_ms >= 0
    # offset 必须严格递增且变化点分别落在 12s、24s 附近
    assert offsets[0][0] < offsets[1][0] < offsets[2][0]
    assert 11500 <= offsets[1][0] <= 13000
    assert 23500 <= offsets[2][0] <= 25000


def test_analyze_bpm_with_offsets_missing_and_decode_failure(tmp_path, monkeypatch):
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(Path("X:/nope.mp3"))
    assert groups is None and offsets == [] and code == "missing" and detail == ""

    f = _make_file(tmp_path)
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: (None, "decode", "ffmpeg error"))
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(f)
    assert groups is None and offsets == [] and code == "decode" and detail == "ffmpeg error"


def test_analyze_bpm_with_offsets_short_audio(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = np.zeros(1000, dtype=np.float32)
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(f)
    assert groups == [] and offsets == [] and code == "too_short" and detail == ""


def test_analyze_bpm_with_offsets_short_track_has_start_only(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track(seconds=6.0)
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(f)
    assert code is None and groups and groups[0][0] == 120
    assert offsets and offsets[0] == (0, groups[0][0])
    assert all(isinstance(ms, int) and isinstance(t, int) for ms, t in offsets)


def test_analyze_bpm_with_offsets_is_ascending_and_plain_integers(tmp_path, monkeypatch):
    f = _make_file(tmp_path)
    raw = _click_track_segments([(100, 10.0), (140, 14.0)])
    monkeypatch.setattr(bpm, "_decode_audio_detailed",
                        lambda p: ((raw, 44100, 1), None, ""))
    _groups, offsets, code, _detail = bpm.analyze_bpm_with_offsets(f)
    assert code is None
    assert offsets[0][0] == 0
    for offset_ms, tempo in offsets:
        assert type(offset_ms) is int and type(tempo) is int
    assert all(offsets[i][0] < offsets[i + 1][0] for i in range(len(offsets) - 1))
