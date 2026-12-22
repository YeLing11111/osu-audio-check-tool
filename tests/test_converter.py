import json

import analyzer
import compliance
import converter
from converter import ConvertAction, TargetFormat
from audio_gen import make_mp3, make_ogg, noise, write_wav
from analyzer import probe_media, sha256_file


def _wav(tmp, sr, seconds=30.0, seed=0):
    n = int(sr * seconds)
    return write_wav(tmp / f"src_{sr}.wav", sr, noise(n, seed))


def _no_temp_left(dest):
    return list(dest.glob(".audio-tool-tmp-*")) == []


def _prov(output):
    p = output.with_name(output.name + ".provenance.json")
    return json.loads(p.read_text(encoding="utf-8"))


def test_wav96_to_mp3(ffmpeg_ok, tmp_path):
    src = _wav(tmp_path, 96000)
    outdir = tmp_path / "out"
    res = converter.convert_one(src, TargetFormat.MP3, outdir)
    assert res.action is ConvertAction.CREATED
    assert res.output is not None and res.output.name == "src_96000.mp3"
    assert res.report.overall is compliance.OverallStatus.COMPLIANT

    info = probe_media(res.output)
    assert info.sample_rate == 48000
    assert info.avg_bitrate_kbps_int == 192
    assert res.output.with_name(res.output.name + ".provenance.json").is_file()
    assert _prov(res.output)["output"]["sha256"] == sha256_file(res.output)
    assert _no_temp_left(outdir)


def test_wav44100_to_mp3_not_upsampled(ffmpeg_ok, tmp_path):
    src = _wav(tmp_path, 44100)
    res = converter.convert_one(src, TargetFormat.MP3, tmp_path / "out")
    assert res.action is ConvertAction.CREATED
    info = probe_media(res.output)
    assert info.sample_rate == 44100
    assert info.avg_bitrate_kbps_int == 192
    assert res.report.overall is compliance.OverallStatus.COMPLIANT


def test_mp3_320_to_mp3(ffmpeg_ok, tmp_path):
    src = make_mp3(tmp_path, 44100, 320, seconds=30, name="src.mp3")
    before = sha256_file(src)
    res = converter.convert_one(src, TargetFormat.MP3, tmp_path / "out")
    assert res.action is ConvertAction.CREATED
    info = probe_media(res.output)
    assert info.avg_bitrate_kbps_int == 192
    assert info.sample_rate == 44100
    assert sha256_file(src) == before  # 源未被修改
    assert res.report.overall is compliance.OverallStatus.COMPLIANT


def test_mp3_320_to_ogg(ffmpeg_ok, tmp_path):
    src = make_mp3(tmp_path, 44100, 320, seconds=30, name="src.mp3")
    src_info = probe_media(src)
    res = converter.convert_one(src, TargetFormat.OGG_VORBIS, tmp_path / "out")
    assert res.action is ConvertAction.CREATED
    info = probe_media(res.output)
    assert 128 <= info.avg_bitrate_kbps_int <= 208
    assert info.avg_bitrate_kbps_int <= src_info.avg_bitrate_kbps_int
    assert info.sample_rate == 44100
    assert res.report.overall is compliance.OverallStatus.COMPLIANT


def test_copy_mode_and_skip(ffmpeg_ok, tmp_path):
    src = make_mp3(tmp_path, 44100, 192, name="src.mp3")
    src_sha = sha256_file(src)

    other = tmp_path / "copyout"
    res = converter.convert_one(src, TargetFormat.MP3, other)
    assert res.action is ConvertAction.CREATED
    assert sha256_file(res.output) == src_sha
    assert _prov(res.output)["conversion"]["mode"] == "copy"

    # 输出目录就是源目录 → 跳过
    res2 = converter.convert_one(src, TargetFormat.MP3, tmp_path)
    assert res2.action is ConvertAction.SKIPPED_ALREADY_COMPLIANT
    assert res2.output is None


def test_mp3_100_fallback(ffmpeg_ok, tmp_path):
    src = make_mp3(tmp_path, 44100, 100, name="low.mp3")
    outdir = tmp_path / "out"

    res = converter.convert_one(src, TargetFormat.MP3, outdir,
                                source_is_highest_confirmed=False)
    assert res.action is ConvertAction.SKIPPED_NOT_CONFIRMED
    assert res.output is None
    assert not outdir.exists() or list(outdir.glob("*.mp3")) == []

    res = converter.convert_one(src, TargetFormat.MP3, outdir,
                                source_is_highest_confirmed=True)
    assert res.action is ConvertAction.CREATED
    info = probe_media(res.output)
    assert info.avg_bitrate_kbps_int == 96
    assert res.report.overall is compliance.OverallStatus.COMPLIANT
    conv = _prov(res.output)["conversion"]
    assert conv["fallback_used"] is True
    assert conv["source_is_highest_confirmed"] is True


def test_collision_and_custom_dir(ffmpeg_ok, tmp_path):
    src = make_mp3(tmp_path, 44100, 320, name="song.mp3")
    outdir = tmp_path / "nested" / "out"
    r1 = converter.convert_one(src, TargetFormat.MP3, outdir)
    assert r1.action is ConvertAction.CREATED
    assert outdir.is_dir()
    assert r1.output.name == "song.mp3"

    r2 = converter.convert_one(src, TargetFormat.MP3, outdir)
    assert r2.action is ConvertAction.CREATED
    assert r2.output.name == "song (1).mp3"
    assert _no_temp_left(outdir)


def test_corrupt_source_fails(ffmpeg_ok, tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not audio at all" * 100)
    outdir = tmp_path / "out"
    res = converter.convert_one(bad, TargetFormat.MP3, outdir)
    assert res.action is ConvertAction.FAILED
    assert res.output is None


def test_explicit_quality_mp3(ffmpeg_ok, tmp_path):
    src = _wav(tmp_path, 96000, seconds=30)
    res = converter.convert_one(src, TargetFormat.MP3, tmp_path / "out",
                                sample_rate_hz=44100, bitrate_kbps=160)
    assert res.action is ConvertAction.CREATED
    info = probe_media(res.output)
    assert info.sample_rate == 44100
    assert info.avg_bitrate_kbps_int == 160
    assert res.report.overall is compliance.OverallStatus.COMPLIANT


def test_explicit_upsample_blocked(ffmpeg_ok, tmp_path):
    src = _wav(tmp_path, 44100, seconds=10)
    res = converter.convert_one(src, TargetFormat.MP3, tmp_path / "out",
                                sample_rate_hz=48000, bitrate_kbps=192)
    assert res.action is ConvertAction.FAILED
    assert res.output is None
    assert "向上编码" in res.message


def test_explicit_bitrate_above_lossy_blocked(ffmpeg_ok, tmp_path):
    src = make_mp3(tmp_path, 44100, 128, seconds=30, name="low.mp3")
    res = converter.convert_one(src, TargetFormat.MP3, tmp_path / "out", bitrate_kbps=192)
    assert res.action is ConvertAction.FAILED
    assert res.output is None
    assert "向上编码" in res.message
