import wave
from pathlib import Path

import pytest

import audio_preview
from audio_gen import sine, write_wav


def test_prepare_decodes_to_stereo_wav_and_reuses_cache(tmp_path, ffmpeg_ok):
    src = write_wav(tmp_path / "src.wav", 44100, sine(44100 // 2, 44100))
    temp_root = tmp_path / "preview"
    preview = audio_preview.AudioPreview(temp_root=temp_root)
    wav, duration = preview.prepare(src)
    assert wav.is_file()
    assert abs(duration - 0.5) < 0.03
    with wave.open(str(wav), "rb") as wf:
        assert wf.getnchannels() == 2
        assert wf.getframerate() == 44100
        assert wf.getsampwidth() == 2
    first_mtime = wav.stat().st_mtime_ns
    wav2, duration2 = preview.prepare(src)
    assert wav2 == wav
    assert duration2 == pytest.approx(duration)
    assert wav.stat().st_mtime_ns == first_mtime
    assert not list(temp_root.glob("*.tmp.wav"))


def test_prepare_missing_file_raises(tmp_path):
    preview = audio_preview.AudioPreview(temp_root=tmp_path)
    with pytest.raises(audio_preview.PreviewError) as exc:
        preview.prepare(tmp_path / "nope.mp3")
    assert exc.value.code == "missing"


def test_prepare_bad_audio_reports_decode_error(tmp_path, ffmpeg_ok):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not an audio file")
    preview = audio_preview.AudioPreview(temp_root=tmp_path / "preview")
    with pytest.raises(audio_preview.PreviewError) as exc:
        preview.prepare(bad)
    assert exc.value.code == "decode"
    assert not list((tmp_path / "preview").glob("*.wav"))


def test_prepare_reports_ffmpeg_error(tmp_path, monkeypatch):
    src = tmp_path / "a.mp3"
    src.write_bytes(b"x")
    preview = audio_preview.AudioPreview(ffmpeg=str(tmp_path / "missing-ffmpeg.exe"),
                                         temp_root=tmp_path / "preview")
    with pytest.raises(audio_preview.PreviewError) as exc:
        preview.prepare(src)
    assert exc.value.code == "ffmpeg"


def test_play_reports_unsupported_on_non_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_preview.os, "name", "posix")
    preview = audio_preview.AudioPreview(temp_root=tmp_path)
    with pytest.raises(audio_preview.PreviewError) as exc:
        preview.play(tmp_path / "x.wav")
    assert exc.value.code == "unsupported"
    preview.stop()  # 不应抛错


def test_slice_from_offset_creates_cached_resume_clip(tmp_path):
    src = write_wav(tmp_path / "src.wav", 44100, sine(44100 * 2, 44100))
    preview = audio_preview.AudioPreview(temp_root=tmp_path)

    # offset 为 0 时直接使用原 WAV
    same, duration = preview.slice_from(src, 0.0)
    assert same == src
    assert abs(duration - 2.0) < 0.03

    clip, remaining = preview.slice_from(src, 0.75)
    assert clip != src and clip.is_file()
    assert abs(remaining - 1.25) < 0.03
    assert abs(preview.wav_duration(clip) - remaining) < 0.03
    with wave.open(str(clip), "rb") as wf:
        assert wf.getnframes() == int(round(remaining * 44100))

    # 同一偏移再次切片复用缓存，不重写文件
    mtime = clip.stat().st_mtime_ns
    clip2, remaining2 = preview.slice_from(src, 0.75)
    assert clip2 == clip
    assert remaining2 == pytest.approx(remaining)
    assert clip.stat().st_mtime_ns == mtime
    assert not list(tmp_path.glob("*.tmp.wav"))

    # 超出结尾的偏移返回解码错误
    with pytest.raises(audio_preview.PreviewError) as exc:
        preview.slice_from(src, 5.0)
    assert exc.value.code == "decode"


class _FakeWinSound:
    SND_FILENAME = 1
    SND_ASYNC = 2
    SND_NODEFAULT = 4

    def __init__(self, error=None):
        self.played = []
        self.error = error

    def PlaySound(self, name, flags):
        if self.error:
            raise self.error
        self.played.append((name, flags))


def test_play_with_offset_uses_resume_clip(tmp_path, monkeypatch):
    src = write_wav(tmp_path / "src.wav", 44100, sine(44100 * 2, 44100))
    preview = audio_preview.AudioPreview(temp_root=tmp_path / "preview")
    fake = _FakeWinSound()
    monkeypatch.setattr(audio_preview.AudioPreview, "_winsound", staticmethod(lambda: fake))

    remaining = preview.play(src, 0.5)
    assert abs(remaining - 1.5) < 0.03
    played, flags = fake.played[0]
    assert Path(played) != src
    assert flags == 7
    assert preview._current == Path(played)
    assert abs(preview.wav_duration(Path(played)) - remaining) < 0.03

    # PlaySound 失败时转成 play 错误并清空当前播放路径
    fake.error = RuntimeError("device busy")
    with pytest.raises(audio_preview.PreviewError) as exc:
        preview.play(src)
    assert exc.value.code == "play"
    assert preview._current is None


def test_close_removes_owned_temp_dir(tmp_path):
    preview = audio_preview.AudioPreview()
    temp_dir = preview._dir()
    (temp_dir / "a.wav").write_bytes(b"x")
    preview.close()
    assert not temp_dir.exists()


def test_close_keeps_external_temp_dir(tmp_path):
    preview = audio_preview.AudioPreview(temp_root=tmp_path)
    preview._dir()
    (tmp_path / "a.wav").write_bytes(b"x")
    preview.close()
    assert (tmp_path / "a.wav").exists()
