import analyzer
from analyzer import UpsampleVerdict, probe_media, round_half_up
from audio_gen import make_mp3, make_wav


def test_round_half_up():
    assert round_half_up(0.4) == 0
    assert round_half_up(0.5) == 1
    assert round_half_up(191.5) == 192
    assert round_half_up(192.4) == 192
    assert round_half_up(127.5) == 128


def test_measure_cbr_mp3(ffmpeg_ok, tmp_path):
    p192 = make_mp3(tmp_path, 44100, 192, seconds=60, name="a192.mp3")
    info = probe_media(p192)
    assert info.codec == "mp3"
    assert not info.lossless
    assert info.sample_rate == 44100
    assert info.avg_bitrate_kbps_int == 192

    p128 = make_mp3(tmp_path, 44100, 128, seconds=60, name="a128.mp3")
    info128 = probe_media(p128)
    assert info128.avg_bitrate_kbps_int == 128


def test_upsample_verdicts(ffmpeg_ok, tmp_path):
    # 标准采样率
    p = make_wav(tmp_path, 44100, 20000, seconds=4, name="std.wav")
    r = analyzer.analyze_upsampling(p)
    assert r.verdict is UpsampleVerdict.STANDARD_RATE

    # 96 kHz，能量止于 20 kHz → 疑似 44.1 升频
    p = make_wav(tmp_path, 96000, 20000, seconds=4, name="s44.wav")
    r = analyzer.analyze_upsampling(p)
    assert r.verdict is UpsampleVerdict.SUSPECTED_44_OR_LOWER
    assert r.cutoff_khz is not None and r.cutoff_khz <= 23.0

    # 96 kHz，能量止于 22.5 kHz → 疑似 48 升频
    p = make_wav(tmp_path, 96000, 22500, seconds=4, name="s48.wav")
    r = analyzer.analyze_upsampling(p)
    assert r.verdict is UpsampleVerdict.SUSPECTED_48

    # 96 kHz，能量延伸到 40 kHz → 未见升频
    p = make_wav(tmp_path, 96000, 40000, seconds=4, name="hi.wav")
    r = analyzer.analyze_upsampling(p)
    assert r.verdict is UpsampleVerdict.NO_EVIDENCE
    assert r.cutoff_khz is not None and r.cutoff_khz >= 0.8 * 48

    # 96 kHz，能量止于 30 kHz → 无法确定
    p = make_wav(tmp_path, 96000, 30000, seconds=4, name="mid.wav")
    r = analyzer.analyze_upsampling(p)
    assert r.verdict is UpsampleVerdict.UNCERTAIN


def test_silence_uncertain(ffmpeg_ok, tmp_path):
    p = make_wav(tmp_path, 96000, None, seconds=2, name="sil.wav")
    r = analyzer.analyze_upsampling(p)
    assert r.verdict is UpsampleVerdict.UNCERTAIN
    assert r.cutoff_khz is None


def test_sha256(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"hello")
    assert analyzer.sha256_file(f) == analyzer.sha256_file(f)
    assert len(analyzer.sha256_file(f)) == 64
