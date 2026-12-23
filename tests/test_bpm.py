import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpm  # noqa: E402


class _FakeCompleted:
    def __init__(self, stdout):
        self.stdout = stdout


def _make_file(tmp_path):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    return f


def test_analyze_bpm_parses_full_output(tmp_path, monkeypatch):
    stdout = ("\nMost probable BPM is 133 (161 samples)\nOther options are:\n"
              "100 BPM (121 samples)\n134 BPM (91 samples)\n160 BPM (85 samples)\n178 BPM (82 samples)\n")
    monkeypatch.setattr(bpm.subprocess, "run", lambda *a, **k: _FakeCompleted(stdout))
    assert bpm.analyze_bpm(_make_file(tmp_path)) == [
        (133, 161), (100, 121), (134, 91), (160, 85), (178, 82),
    ]


def test_analyze_bpm_parses_double_as_suffix(tmp_path, monkeypatch):
    stdout = "Most probable BPM is 66, or double as 132 (5 samples)\nOther options are:\n90 BPM (10 samples)\n"
    monkeypatch.setattr(bpm.subprocess, "run", lambda *a, **k: _FakeCompleted(stdout))
    assert bpm.analyze_bpm(_make_file(tmp_path)) == [(66, 5), (90, 10)]


def test_analyze_bpm_caps_at_five(tmp_path, monkeypatch):
    lines = ["Most probable BPM is 100 (10 samples)"]
    for i in range(2, 8):
        lines.append(f"{i * 10} BPM (10 samples)")
    monkeypatch.setattr(bpm.subprocess, "run", lambda *a, **k: _FakeCompleted("\n".join(lines) + "\n"))
    res = bpm.analyze_bpm(_make_file(tmp_path))
    assert len(res) == 5
    assert res[0] == (100, 10)


def test_analyze_bpm_missing_file_returns_none():
    assert bpm.analyze_bpm(Path("X:/nope.mp3")) is None


def test_analyze_bpm_no_bpm_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(bpm.subprocess, "run", lambda *a, **k: _FakeCompleted("nothing here\n"))
    assert bpm.analyze_bpm(_make_file(tmp_path)) == []
