import json

import app as appmod
import i18n
import netease


def test_download_dir_persistence_roundtrip(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(appmod, "_settings_file", lambda: settings)

    # 无配置时返回空字符串，由界面回退默认目录
    assert appmod.load_saved_download_dir() == ""

    appmod.save_download_dir(r"D:\Music\Osu")
    assert appmod.load_saved_download_dir() == r"D:\Music\Osu"
    assert json.loads(settings.read_text(encoding="utf-8"))["download_dir"] == r"D:\Music\Osu"

    # 与语言设置合并，互不覆盖
    appmod.save_language("en")
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data == {"lang": "en", "download_dir": r"D:\Music\Osu"}

    appmod.save_download_dir(r"E:\Audio")
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data == {"lang": "en", "download_dir": r"E:\Audio"}

    # 损坏或非对象配置回退空字符串
    for bad in ("not json", "[]", json.dumps({"download_dir": 123})):
        settings.write_text(bad, encoding="utf-8")
        assert appmod.load_saved_download_dir() == ""

    # 写入失败时静默忽略
    settings.write_text(json.dumps({"lang": "ru"}), encoding="utf-8")
    before = settings.read_text(encoding="utf-8")
    monkeypatch.setattr(appmod, "_write_json_atomic",
                        lambda path, data: (_ for _ in ()).throw(OSError("disk full")))
    appmod.save_download_dir(r"D:\Nope")
    assert settings.read_text(encoding="utf-8") == before


def test_download_error_and_state_keys_exist_in_all_languages():
    keys = set(appmod.DL_ERROR_KEYS.values())
    keys |= {"dl_state_" + state for state in
             ("pending", "fetching", "downloading", "done", "trial",
              "failed", "skipped", "cancelled")}
    keys |= {"dl_preview_idle", "dl_preview_preparing", "dl_preview_playing",
             "dl_preview_stopped", "dl_preview_failed", "dl_preview_unsupported"}
    for lang in i18n.LANGS:
        catalog = i18n.CATALOG[lang]
        missing = sorted(k for k in keys if k not in catalog)
        assert not missing, (lang, missing)


def test_mix_hex_and_fmt_size():
    assert appmod._mix_hex("#000000", "#FFFFFF", 0.0) == "#000000"
    assert appmod._mix_hex("#000000", "#FFFFFF", 1.0) == "#FFFFFF"
    assert appmod._mix_hex("#000000", "#FFFFFF", 0.5) == "#808080"
    assert appmod._fmt_size(512) == "512 B"
    assert appmod._fmt_size(2048) == "2 KB"
    assert appmod._fmt_size(3 * 1024 * 1024) == "3.0 MB"


class FakeLabel:
    def __init__(self):
        self.options = {}

    def configure(self, **kwargs):
        self.options.update(kwargs)


class StubApp:
    def __init__(self):
        self.lang = "zh-CN"
        self.dl_items = {}
        self.dl_preview_lbl = FakeLabel()
        self._preview_state = ("dl_preview_idle", {})

    def t(self, key, **kwargs):
        return i18n.translate(self.lang, key, **kwargs)

    def _refresh_dl_preview_label(self):
        appmod.App._refresh_dl_preview_label(self)


def _track(tid, name="歌", artists="歌手"):
    return netease.Track(id=tid, name=name, artists=artists)


def test_dl_row_values_and_tags_cover_states():
    stub = StubApp()
    stub.dl_items = {
        "dl-1": {"index": 1, "track": _track("1", "待定"), "state": "pending",
                 "progress": 0.0, "downloaded": 0, "total": 0},
        "dl-2": {"index": 2, "track": _track("2", "下载中"), "state": "downloading",
                 "progress": 42.4, "downloaded": 42, "total": 100},
        "dl-3": {"index": 3, "track": _track("3", "未知大小"), "state": "downloading",
                 "progress": 0.0, "downloaded": 2048, "total": 0},
        "dl-4": {"index": 4, "track": _track("4", "完成"), "state": "done",
                 "progress": 100.0, "downloaded": 1, "total": 1},
        "dl-5": {"index": 5, "track": _track("5", "试听", "无名"), "state": "trial",
                 "progress": 100.0, "downloaded": 1, "total": 1},
        "dl-6": {"index": 6, "track": _track("6", "失败"), "state": "failed",
                 "progress": 0.0, "downloaded": 0, "total": 0},
        "dl-7": {"index": 7, "track": _track("7", "跳过"), "state": "skipped",
                 "progress": 0.0, "downloaded": 0, "total": 0},
        "dl-8": {"index": 8, "track": _track("8", "取消"), "state": "cancelled",
                 "progress": 0.0, "downloaded": 0, "total": 0},
    }
    row = lambda iid: appmod.App._dl_row_values(stub, iid)
    tags = lambda iid: appmod.App._dl_row_tags(stub, iid)

    assert row("dl-1") == ("1", "待定", "歌手", "等待中", "—")
    assert row("dl-2")[3:] == ("下载中", "42%")
    assert row("dl-3")[4] == "2 KB"
    assert row("dl-4")[3:] == ("已完成", "100%")
    assert row("dl-5")[2:4] == ("无名", "试听片段")
    assert row("dl-6")[3] == "失败"
    assert row("dl-7")[3] == "跳过"
    assert row("dl-8")[3] == "已取消"

    assert tags("dl-1") == ("even",)
    assert tags("dl-2") == ("odd",)
    assert tags("dl-4") == ("dl_done",)
    assert tags("dl-5") == ("dl_trial",)
    assert tags("dl-6") == ("dl_fail",)
    assert tags("dl-7") == ("dl_skip",)
    assert tags("dl-8") == ("dl_cancel",)


def test_dl_error_text_maps_codes_and_falls_back_to_unknown():
    stub = StubApp()
    assert stub.t("dl_err_empty") == i18n.translate("zh-CN", "dl_err_empty")
    assert appmod.App._dl_error_text(stub, "network", "timeout") == \
        i18n.translate("zh-CN", "dl_err_network", detail="timeout")
    assert appmod.App._dl_error_text(stub, "no_url", "-110") == \
        i18n.translate("zh-CN", "dl_err_no_url")
    assert appmod.App._dl_error_text(stub, "weird", "boom") == \
        i18n.translate("zh-CN", "dl_err_unknown", detail="boom")
    assert appmod.App._dl_error_text(stub, "weird", "") == \
        i18n.translate("zh-CN", "dl_err_unknown", detail="weird")


def test_preview_state_updates_label_in_current_language():
    stub = StubApp()
    appmod.App._set_preview_state(stub, "dl_preview_playing", name="海阔天空")
    assert stub.dl_preview_lbl.options["text"] == \
        i18n.translate("zh-CN", "dl_preview_playing", name="海阔天空")
    stub.lang = "en"
    appmod.App._refresh_dl_preview_label(stub)
    assert stub.dl_preview_lbl.options["text"] == \
        i18n.translate("en", "dl_preview_playing", name="海阔天空")
