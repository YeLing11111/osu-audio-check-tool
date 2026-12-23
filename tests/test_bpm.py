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
