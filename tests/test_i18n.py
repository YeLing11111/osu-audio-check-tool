import json
import re
import string
from pathlib import Path

import pytest

import analyzer
import app as appmod
import compliance
import i18n

ROOT = Path(__file__).resolve().parents[1]


def _fields(template: str) -> set[str]:
    out = set()
    for _lit, field, _spec, _conv in string.Formatter().parse(template):
        if field is not None:
            out.add(field.split(".")[0].split("[")[0])
    return out


def test_catalog_keys_and_placeholders_match_across_languages():
    base = i18n.CATALOG["zh-CN"]
    for lang in i18n.LANGS:
        assert set(i18n.CATALOG[lang]) == set(base), f"key mismatch in {lang}"
        for key, text in base.items():
            assert _fields(i18n.CATALOG[lang][key]) == _fields(text), f"{lang} placeholder mismatch: {key}"
    assert i18n.DEFAULT_LANG in i18n.CATALOG
    assert set(i18n.LANG_LABELS) == set(i18n.LANGS)


def test_rule_text_covers_all_compliance_codes():
    src = (ROOT / "compliance.py").read_text(encoding="utf-8")
    codes = set(re.findall(r'code="([a-z0-9_]+)"', src))
    assert codes == set(i18n.RULE_TEXT)
    for code, entry in i18n.RULE_TEXT.items():
        assert set(entry) == set(i18n.LANGS), f"missing translation for {code}"
        for lang in i18n.LANGS:
            summary, detail = entry[lang]
            assert summary.strip()


def _info(path: str, *, codec="mp3", container="mp3", sr=48000, lossless=False, kbps=192.0):
    return analyzer.MediaInfo(
        path=Path(path), size_bytes=1, duration_sec=100.0, container=container, codec=codec,
        sample_rate=sr, channels=2, bit_depth=None, lossless=lossless,
        avg_bitrate_kbps=kbps, avg_bitrate_kbps_int=int(kbps),
    )


def _spec(verdict, cutoff=24.0):
    return analyzer.SpectrumResult(
        cutoff_khz=cutoff, verdict=verdict, summary="",
        freq_hz=[], level_db=[], analyzed_seconds=0.0,
    )


def test_rule_localization_formats_and_matches_chinese_defaults():
    mp3 = _info("X:/a.mp3")
    ogg = _info("X:/a.ogg", codec="vorbis", container="ogg", sr=44100, kbps=160.0)
    bad_ogg = _info("X:/a.ogg", codec="opus", container="ogg", kbps=128.0)
    flac = _info("X:/a.flac", codec="", container="flac", sr=96000, lossless=True, kbps=0.0)
    weird = analyzer.MediaInfo(
        path=Path("X:/noext"), size_bytes=1, duration_sec=1.0, container="", codec="",
        sample_rate=44100, channels=2, bit_depth=None, lossless=False,
        avg_bitrate_kbps=0.0, avg_bitrate_kbps_int=0,
    )
    low = _info("X:/low.mp3", sr=44100, kbps=96.0)
    high_lossy = _info("X:/hi.mp3", kbps=200.0)
    up_sr = _info("X:/up.mp3", sr=96000)
    prov_lossless = {"source": {"lossless": True, "sample_rate": 44100, "avg_bitrate_kbps": 900.0},
                     "conversion": {}}
    prov_low_ok = {"source": {"lossless": False, "sample_rate": 44100, "avg_bitrate_kbps": 96.0},
                   "conversion": {"source_is_highest_confirmed": True}}
    prov_up_br = {"source": {"lossless": False, "sample_rate": 48000, "avg_bitrate_kbps": 128.0},
                  "conversion": {}}

    rules = [
        compliance._check_format(mp3), compliance._check_format(ogg),
        compliance._check_format(bad_ogg), compliance._check_format(flac),
        compliance._check_format(weird), compliance._check_bitrate_max(flac),
        compliance._check_bitrate_max(mp3), compliance._check_bitrate_max(high_lossy),
        compliance._check_sample_rate_max(mp3), compliance._check_sample_rate_max(up_sr),
        compliance._check_bitrate_min(flac, None), compliance._check_bitrate_min(low, None),
        compliance._check_bitrate_min(mp3, None), compliance._check_bitrate_min(low, prov_lossless),
        compliance._check_bitrate_min(low, prov_low_ok), compliance._check_bitrate_min(low, prov_up_br),
        compliance._check_bitrate_min(low, {"source": prov_low_ok["source"], "conversion": {}}),
        compliance._check_no_up_encoding(_spec(analyzer.UpsampleVerdict.STANDARD_RATE)),
        compliance._check_no_up_encoding(_spec(analyzer.UpsampleVerdict.NO_EVIDENCE, 30.5)),
        compliance._check_no_up_encoding(_spec(analyzer.UpsampleVerdict.SUSPECTED_44_OR_LOWER, 22.0)),
        compliance._check_no_up_encoding(_spec(analyzer.UpsampleVerdict.SUSPECTED_48, 24.5)),
        compliance._check_no_up_encoding(_spec(analyzer.UpsampleVerdict.UNCERTAIN, 26.0)),
        compliance._check_no_up_encoding(_spec(analyzer.UpsampleVerdict.UNCERTAIN, None)),
    ]
    assert {r.code for r in rules} == set(i18n.RULE_TEXT)

    for rule in rules:
        assert i18n.localize_rule("zh-CN", rule) == (rule.summary, rule.detail), rule.code
        for lang in i18n.LANGS:
            summary, detail = i18n.localize_rule(lang, rule)
            assert summary.strip(), (rule.code, lang)
            assert "{" not in summary and "{" not in detail, (rule.code, lang)
            if lang in ("en", "ru"):
                assert not re.search(r"[\u4e00-\u9fff]", summary + detail), (rule.code, lang)

    # fallback words for missing codec / extension
    for lang in i18n.LANGS:
        _s, detail = i18n.localize_rule(lang, compliance._check_format(weird))
        assert i18n.translate(lang, "unknown_word") in detail
        assert i18n.translate(lang, "none_ext_word") in detail


def test_language_persistence_roundtrip(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(appmod, "_settings_file", lambda: settings)

    # 无配置文件时回退默认语言
    assert appmod.load_saved_language() == i18n.DEFAULT_LANG

    # 保存后能读回，且不残留临时文件
    appmod.save_language("ru")
    assert appmod.load_saved_language() == "ru"
    assert json.loads(settings.read_text(encoding="utf-8"))["lang"] == "ru"
    assert not list(tmp_path.glob("*.tmp"))

    # 保留 settings.json 里的其他设置键
    settings.write_text(json.dumps({"lang": "zh-TW", "other": 1}), encoding="utf-8")
    appmod.save_language("en")
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data == {"lang": "en", "other": 1}

    # 非法语言或损坏文件回退默认语言
    settings.write_text(json.dumps({"lang": "xx"}), encoding="utf-8")
    assert appmod.load_saved_language() == i18n.DEFAULT_LANG
    settings.write_text(json.dumps(["en"]), encoding="utf-8")
    assert appmod.load_saved_language() == i18n.DEFAULT_LANG
    settings.write_text("not json", encoding="utf-8")
    assert appmod.load_saved_language() == i18n.DEFAULT_LANG

    # 非法值不写入
    settings.write_text(json.dumps({"lang": "ru"}), encoding="utf-8")
    appmod.save_language("xx")
    assert json.loads(settings.read_text(encoding="utf-8")) == {"lang": "ru"}

    # 写入失败时静默忽略，不抛异常
    before = settings.read_text(encoding="utf-8")
    monkeypatch.setattr(appmod, "_write_json_atomic",
                        lambda path, data: (_ for _ in ()).throw(OSError("disk full")))
    appmod.save_language("en")
    assert settings.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_translate_formats_all_catalog_entries(lang):
    for key, text in i18n.CATALOG[lang].items():
        value = text.format(
            n=3, m=1, total=2, done=1, created=1, skipped=2, failed=3,
            names="a\nb", p="C:/x", msg="boom", path="p", spec="s", hints="h",
            names_="", status="s", name="n", summary="x", detail="d", kbps=192,
            cutoff=20.5, x="20.5", kmsg="",
        ) if _fields(text) else text
        assert "{" not in value and "}" not in value, (lang, key, value)
        assert value.strip(), (lang, key)
