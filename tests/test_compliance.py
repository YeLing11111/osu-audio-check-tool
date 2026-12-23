import compliance
import analyzer
from compliance import OverallStatus, RuleId, RuleStatus, check_file, write_provenance
from audio_gen import make_mp3, make_ogg, make_wav, write_wav, noise
from analyzer import sha256_file


def _prov(output, src_sr, src_lossless, src_avg, confirmed=False):
    data = {
        "schema_version": 1,
        "output": {
            "filename": output.name,
            "sha256": sha256_file(output),
            "format": "mp3",
            "sample_rate": 44100,
            "avg_bitrate_kbps": 192.0,
        },
        "source": {
            "filename": "src.bin",
            "sha256": None,
            "codec": "flac" if src_lossless else "mp3",
            "lossless": src_lossless,
            "sample_rate": src_sr,
            "avg_bitrate_kbps": src_avg,
        },
        "conversion": {
            "mode": "transcode",
            "target_format": "mp3",
            "sample_rate": 44100,
            "target_bitrate_kbps": 192,
            "fallback_used": False,
            "source_is_highest_confirmed": confirmed,
        },
    }
    write_provenance(output, data)
    return data


def _rule(report, rule_id):
    return next(r for r in report.rules if r.rule_id is rule_id)


def _spec(verdict, cutoff=24.0):
    return analyzer.SpectrumResult(
        cutoff_khz=cutoff, verdict=verdict, summary="",
        freq_hz=[], level_db=[], analyzed_seconds=0.0,
    )


def test_no_up_encoding_maps_every_verdict():
    V = analyzer.UpsampleVerdict
    cases = [
        (_spec(V.STANDARD_RATE, 21.0), RuleStatus.PASS, "no_up_pass_standard", None),
        (_spec(V.NO_EVIDENCE, 30.5), RuleStatus.PASS, "no_up_pass_no_evidence", "30.5 kHz"),
        (_spec(V.SUSPECTED_44_OR_LOWER, 22.0), RuleStatus.FAIL, "no_up_fail_suspect44", "22.0 kHz"),
        (_spec(V.SUSPECTED_48, 24.5), RuleStatus.FAIL, "no_up_fail_suspect48", "24.5 kHz"),
        (_spec(V.UNCERTAIN, 26.0), RuleStatus.UNKNOWN, "no_up_unknown_uncertain", "26.0 kHz"),
        (_spec(V.UNCERTAIN, None), RuleStatus.UNKNOWN, "no_up_unknown_unanalyzable", None),
        (None, RuleStatus.UNKNOWN, "no_up_unknown_unanalyzable", None),
    ]
    for spec, status, code, needle in cases:
        rule = compliance._check_no_up_encoding(spec)
        assert rule.rule_id is RuleId.NO_UP_ENCODING
        assert rule.status is status, code
        assert rule.code == code
        if needle:
            assert needle in rule.summary


def test_mp3_192_no_provenance_passes(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 192, name="a.mp3")
    rep = check_file(p)
    assert rep.provenance_used is False
    assert _rule(rep, RuleId.FORMAT).status is RuleStatus.PASS
    assert _rule(rep, RuleId.BITRATE_MAX).status is RuleStatus.PASS
    assert _rule(rep, RuleId.SAMPLE_RATE_MAX).status is RuleStatus.PASS
    assert _rule(rep, RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE).status is RuleStatus.PASS
    assert _rule(rep, RuleId.NO_UP_ENCODING).status is RuleStatus.PASS
    assert rep.overall is OverallStatus.COMPLIANT


def test_mp3_256_fails_bitrate_max(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 256, name="a.mp3")
    rep = check_file(p)
    assert _rule(rep, RuleId.BITRATE_MAX).status is RuleStatus.FAIL
    assert rep.overall is OverallStatus.NON_COMPLIANT


def test_ogg_opus_fails_format(ffmpeg_ok, tmp_path):
    p = make_ogg(tmp_path, 48000, kbps=128, name="a.ogg", codec="libopus")
    rep = check_file(p)
    assert _rule(rep, RuleId.FORMAT).status is RuleStatus.FAIL
    assert _rule(rep, RuleId.BITRATE_MAX).status is RuleStatus.UNKNOWN
    assert rep.overall is OverallStatus.NON_COMPLIANT


def test_ogg_vorbis_96k_fails_sample_rate(ffmpeg_ok, tmp_path):
    p = make_ogg(tmp_path, 96000, q=5, name="a.ogg")
    rep = check_file(p)
    assert _rule(rep, RuleId.FORMAT).status is RuleStatus.PASS
    assert _rule(rep, RuleId.SAMPLE_RATE_MAX).status is RuleStatus.FAIL
    assert rep.overall is OverallStatus.NON_COMPLIANT


def test_mp3_96_no_provenance_unknown_min(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 96, name="a.mp3")
    rep = check_file(p)
    assert _rule(rep, RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE).status is RuleStatus.UNKNOWN
    assert rep.overall is OverallStatus.NEEDS_REVIEW


def test_provenance_compliant(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 192, name="a.mp3")
    _prov(p, src_sr=96000, src_lossless=True, src_avg=1820.0)
    rep = check_file(p)
    assert rep.provenance_used is True
    assert rep.overall is OverallStatus.COMPLIANT
    no_up = _rule(rep, RuleId.NO_UP_ENCODING)
    assert no_up.status is RuleStatus.PASS
    assert no_up.code == "no_up_pass_standard"
    assert "升频检查" in no_up.summary


def test_provenance_stale_hash(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 192, name="a.mp3")
    _prov(p, src_sr=96000, src_lossless=True, src_avg=1820.0)
    # 修改输出文件 → 哈希不匹配 → 等同无来源记录
    with open(p, "ab") as fh:
        fh.write(b"\x00")
    rep = check_file(p)
    assert rep.provenance_used is False
    assert _rule(rep, RuleId.NO_UP_ENCODING).status is RuleStatus.PASS


def test_no_up_encoding_ignores_provenance(ffmpeg_ok, tmp_path):
    # 来源记录显示上采样 / 向上编码，但升频检查结论为标准采样率 → 通过
    p = make_mp3(tmp_path, 48000, 192, name="a.mp3")
    _prov(p, src_sr=44100, src_lossless=True, src_avg=1820.0)
    rep = check_file(p, spec=_spec(analyzer.UpsampleVerdict.STANDARD_RATE))
    no_up = _rule(rep, RuleId.NO_UP_ENCODING)
    assert no_up.status is RuleStatus.PASS
    assert no_up.code == "no_up_pass_standard"

    p2 = make_mp3(tmp_path, 44100, 160, name="b.mp3")
    _prov(p2, src_sr=44100, src_lossless=False, src_avg=128.0)
    rep2 = check_file(p2, spec=_spec(analyzer.UpsampleVerdict.STANDARD_RATE))
    assert _rule(rep2, RuleId.NO_UP_ENCODING).status is RuleStatus.PASS


def test_no_up_encoding_spectrum_fail_with_provenance(ffmpeg_ok, tmp_path):
    # 来源记录显示来源为 96 kHz 无损，但升频检查疑似升频 → 未通过
    p = make_mp3(tmp_path, 44100, 192, name="a.mp3")
    _prov(p, src_sr=96000, src_lossless=True, src_avg=1820.0)
    rep = check_file(p, spec=_spec(analyzer.UpsampleVerdict.SUSPECTED_44_OR_LOWER, 22.0))
    no_up = _rule(rep, RuleId.NO_UP_ENCODING)
    assert no_up.status is RuleStatus.FAIL
    assert no_up.code == "no_up_fail_suspect44"
    assert rep.overall is OverallStatus.NON_COMPLIANT


def test_no_up_encoding_uncertain_needs_review(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 192, name="a.mp3")
    rep = check_file(p, spec=_spec(analyzer.UpsampleVerdict.UNCERTAIN, None))
    assert _rule(rep, RuleId.NO_UP_ENCODING).status is RuleStatus.UNKNOWN
    assert rep.overall is OverallStatus.NEEDS_REVIEW


def test_min_rule_source_above_128(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 96, name="a.mp3")
    _prov(p, src_sr=44100, src_lossless=False, src_avg=160.0)
    rep = check_file(p)
    assert _rule(rep, RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE).status is RuleStatus.FAIL


def test_min_rule_fallback(ffmpeg_ok, tmp_path):
    p = make_mp3(tmp_path, 44100, 96, name="a.mp3")
    _prov(p, src_sr=44100, src_lossless=False, src_avg=100.0, confirmed=False)
    rep = check_file(p)
    assert _rule(rep, RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE).status is RuleStatus.UNKNOWN

    _prov(p, src_sr=44100, src_lossless=False, src_avg=100.0, confirmed=True)
    rep = check_file(p)
    assert _rule(rep, RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE).status is RuleStatus.PASS
    assert rep.overall is OverallStatus.COMPLIANT


def test_overall_priority():
    rules = [
        compliance.RuleResult(RuleId.FORMAT, RuleStatus.PASS, ""),
        compliance.RuleResult(RuleId.BITRATE_MAX, RuleStatus.UNKNOWN, ""),
        compliance.RuleResult(RuleId.SAMPLE_RATE_MAX, RuleStatus.PASS, ""),
        compliance.RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.PASS, ""),
        compliance.RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.UNKNOWN, ""),
    ]
    assert compliance.overall_from(rules) is OverallStatus.NEEDS_REVIEW
    rules[0] = compliance.RuleResult(RuleId.FORMAT, RuleStatus.FAIL, "")
    assert compliance.overall_from(rules) is OverallStatus.NON_COMPLIANT
    rules[0] = compliance.RuleResult(RuleId.FORMAT, RuleStatus.PASS, "")
    rules[1] = compliance.RuleResult(RuleId.BITRATE_MAX, RuleStatus.PASS, "")
    rules[4] = compliance.RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.PASS, "")
    assert compliance.overall_from(rules) is OverallStatus.COMPLIANT


def test_wav_fails_format(ffmpeg_ok, tmp_path):
    p = make_wav(tmp_path, 44100, 20000, name="a.wav")
    rep = check_file(p)
    assert _rule(rep, RuleId.FORMAT).status is RuleStatus.FAIL
    assert rep.overall is OverallStatus.NON_COMPLIANT
