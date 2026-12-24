import json
import queue
import threading
from pathlib import Path

import pytest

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
             "dl_preview_paused", "dl_preview_stopped", "dl_preview_failed",
             "dl_preview_unsupported"}
    keys |= {"dl_subtitle", "dl_quality_select", "dl_quality_hint",
             "dl_play", "dl_pause", "dl_replay", "dl_volume",
             "dl_menu_view_info", "dl_menu_open_explorer",
             "entry_menu_cut", "entry_menu_copy", "entry_menu_paste",
             "entry_menu_select_all",
             "dl_info_title", "dl_info_name", "dl_info_artist", "dl_info_album",
             "dl_info_status", "dl_info_quality", "dl_info_path", "dl_info_spec",
             "dl_info_duration", "dl_info_bitrate", "dl_info_size",
             "dl_open_failed", "dl_err_probe"}
    keys |= {key for _code, key in appmod.DL_LEVELS}
    for lang in i18n.LANGS:
        catalog = i18n.CATALOG[lang]
        missing = sorted(k for k in keys if k not in catalog)
        assert not missing, (lang, missing)


def test_download_levels_order_default_and_labels():
    assert [code for code, _key in appmod.DL_LEVELS] == [
        "standard", "higher", "exhigh", "lossless", "hires", "jyeffect", "sky", "jymaster",
    ]
    assert appmod.DEFAULT_DL_LEVEL_INDEX == 4
    assert appmod.DL_LEVELS[appmod.DEFAULT_DL_LEVEL_INDEX][0] == "hires"
    assert i18n.translate("zh-CN", "dl_subtitle") == "目前仅支持网易云音乐单曲与歌单"

    zt = [i18n.translate("zh-CN", key) for _code, key in appmod.DL_LEVELS]
    assert zt == ["标准", "较高", "极高", "无损", "Hi-Res", "高清环绕声", "沉浸环绕声", "超清母带"]


class _FakeBox:
    def __init__(self, idx):
        self.idx = idx

    def current(self):
        return self.idx


def test_selected_dl_level_reads_combobox_and_falls_back_to_hires():
    stub = StubApp()
    assert appmod.App._selected_dl_level(stub) == "hires"
    stub.dl_level_box = _FakeBox(0)
    assert appmod.App._selected_dl_level(stub) == "standard"
    stub.dl_level_box = _FakeBox(7)
    assert appmod.App._selected_dl_level(stub) == "jymaster"
    stub.dl_level_box = _FakeBox(-1)
    assert appmod.App._selected_dl_level(stub) == "hires"
    stub.dl_level_box = _FakeBox(99)
    assert appmod.App._selected_dl_level(stub) == "hires"


def test_mix_hex_and_fmt_size():
    assert appmod._mix_hex("#000000", "#FFFFFF", 0.0) == "#000000"
    assert appmod._mix_hex("#000000", "#FFFFFF", 1.0) == "#FFFFFF"
    assert appmod._mix_hex("#000000", "#FFFFFF", 0.5) == "#808080"
    assert appmod._fmt_size(512) == "512 B"
    assert appmod._fmt_size(2048) == "2 KB"
    assert appmod._fmt_size(3 * 1024 * 1024) == "3.0 MB"
    assert appmod._fmt_clock(0) == "0:00"
    assert appmod._fmt_clock(59.9) == "0:59"
    assert appmod._fmt_clock(3661.5) == "1:01:01"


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


def test_dl_info_text_formats_track_and_probed_media(tmp_path):
    stub = StubApp()
    path = tmp_path / "song.flac"
    track = netease.Track(id="1", name="海阔天空", artists="Beyond", album="乐与怒")
    item = {"index": 1, "track": track, "state": "done", "path": path, "level": "lossless"}
    probed = {
        "spec": "FLAC 96 kHz / 24bit",
        "duration": 326.0,
        "bitrate": 2312.5,
        "size": 5 * 1024 * 1024,
    }
    text = appmod.App._dl_info_text(stub, item, probed)
    assert "海阔天空" in text
    assert "Beyond" in text
    assert "乐与怒" in text
    assert str(path) in text
    assert "FLAC 96 kHz / 24bit" in text
    assert "5:26" in text
    assert "2312.5 kbps" in text
    assert "5.0 MB" in text
    assert i18n.translate("zh-CN", "dl_level_lossless") in text

    err = appmod.App._dl_info_text(stub, item, None, error="boom")
    assert "boom" in err

    item2 = {"index": 2, "track": _track("2", "无名", "歌手"), "state": "failed", "path": None}
    text2 = appmod.App._dl_info_text(stub, item2)
    assert "—" in text2
    assert i18n.translate("zh-CN", "dl_state_failed") in text2
    assert i18n.translate("zh-CN", "dl_info_quality") not in text2


def test_reveal_in_explorer_selects_file_on_windows(tmp_path, monkeypatch):
    target = tmp_path / "song.flac"
    target.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(appmod.os, "name", "nt")
    monkeypatch.setattr(appmod.subprocess, "Popen", lambda *args, **kwargs: calls.append(args))
    appmod._reveal_in_explorer(target)
    assert calls == [(["explorer", "/select,", str(target)],)]


def test_dl_prepare_worker_forwards_selected_level(monkeypatch, tmp_path):
    posted = []

    class FakeClient:
        def __init__(self, cookie=None):
            self.cookie = cookie

        def fetch_song(self, song_id):
            return _track(song_id, "歌", "手")

        def close(self):
            pass

    monkeypatch.setattr(appmod.netease, "NeteaseClient", FakeClient)
    app = object.__new__(appmod.App)
    app.post = lambda *args: posted.append(args)
    app._dl_prepare_worker(
        "https://music.163.com/song?id=123", tmp_path, {}, threading.Event(), "jymaster",
    )
    assert posted and posted[0][0] == "dl_prepared"
    payload = posted[0][2]
    assert payload["level"] == "jymaster"
    assert payload["kind"] == "song"
    assert payload["tracks"][0].id == "123"


def test_dl_worker_passes_formatted_level_to_download_track(monkeypatch, tmp_path):
    posts = []
    seen = {}

    class FakeClient:
        def __init__(self, cookie=None):
            self.cookie = cookie

        def close(self):
            seen["closed"] = True

    def fake_download(track, folder, client, *, level="hires", **_kwargs):
        seen["level"] = level
        seen["track_id"] = track.id
        return netease.DownloadedTrack(
            path=tmp_path / "out.flac",
            song=netease.SongUrl(url="u", ext=".flac", trial=False),
        )

    monkeypatch.setattr(appmod.netease, "NeteaseClient", FakeClient)
    monkeypatch.setattr(appmod.netease, "download_track", fake_download)
    app = object.__new__(appmod.App)
    app.post = lambda *args: posts.append(args)
    jobs = queue.Queue()
    jobs.put(("dl-1", _track("77", "歌", "手")))
    app._dl_worker(jobs, tmp_path, {}, "sky", threading.Event(), set(), threading.Lock())
    assert seen == {"level": "sky", "track_id": "77", "closed": True}
    done = [p for p in posts if p[0] == "dl_track_done"]
    assert done and done[0][1] == "dl-1"
    assert done[0][2]["state"] == "done"
    assert done[0][2]["path"] == str(tmp_path / "out.flac")


class FakeButton:
    def __init__(self):
        self.enabled = None

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)


class FakeTree:
    def __init__(self, selected=()):
        self._selected = list(selected)

    def selection(self):
        return tuple(self._selected)


class FakeRoot:
    def __init__(self):
        self.jobs = {}
        self.cancelled = []
        self._seq = 0

    def after(self, ms, func):
        self._seq += 1
        self.jobs[self._seq] = (ms, func)
        return self._seq

    def after_cancel(self, job):
        self.cancelled.append(job)
        self.jobs.pop(job, None)


class FakePreview:
    def __init__(self):
        self.calls = []
        self.stops = 0

    def play(self, wav, offset=0.0, volume=1.0):
        self.calls.append((Path(wav), float(offset), float(volume)))
        return 100.0 - float(offset)

    def stop(self):
        self.stops += 1

    def close(self):
        pass


class FakeSlider:
    def __init__(self):
        self.value = 0.0
        self.enabled = None
        self.dragging = False

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)

    def set_value(self, value):
        self.value = float(value)

    def get(self):
        return self.value

    def is_dragging(self):
        return self.dragging


def _make_preview_app(tmp_path):
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    app = object.__new__(appmod.App)
    app.lang = "zh-CN"
    app.root = FakeRoot()
    app.preview = FakePreview()
    app.dl_items = {
        "dl-1": {
            "index": 1, "track": _track("1", "歌", "手"), "state": "done",
            "progress": 100.0, "downloaded": 1, "total": 1,
            "path": song, "code": "", "detail": "", "level": "hires",
        },
    }
    app.dl_order = ["dl-1"]
    app.dl_tree = FakeTree(["dl-1"])
    app.dl_play_btn = FakeButton()
    app.dl_pause_btn = FakeButton()
    app.dl_replay_btn = FakeButton()
    app.dl_preview_lbl = FakeLabel()
    app.dl_seek_bar = FakeSlider()
    app.dl_time_lbl = FakeLabel()
    app.dl_volume_pct_lbl = FakeLabel()
    app._preview_token = 0
    app._preview_preparing_token = None
    app._preview_playing_token = None
    app._preview_iid = None
    app._preview_wav = None
    app._preview_duration = 0.0
    app._preview_offset = 0.0
    app._preview_started_at = 0.0
    app._preview_paused = False
    app._preview_after = None
    app._preview_tick_after = None
    app._preview_volume = 1.0
    app._preview_state = ("dl_preview_idle", {})
    return app


def _preview_buttons(app):
    return (app.dl_play_btn.enabled, app.dl_pause_btn.enabled, app.dl_replay_btn.enabled)


def test_preview_play_pause_resume_replay_and_finish(tmp_path, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(appmod.time, "monotonic", lambda: now[0])
    app = _make_preview_app(tmp_path)
    wav = tmp_path / "decoded.wav"
    wav.write_bytes(b"x")

    app._refresh_dl_preview_buttons()
    assert _preview_buttons(app) == (True, False, True)

    # 模拟解码完成回调：从头开始播放
    app._preview_token = 1
    app._preview_preparing_token = 1
    app._preview_iid = "dl-1"
    app._handle_preview_ready(1, {"wav": str(wav), "duration": 100.0, "iid": "dl-1"})
    assert app.preview.calls == [(wav, 0.0, 1.0)]
    assert app._preview_state[0] == "dl_preview_playing"
    assert _preview_buttons(app) == (False, True, True)
    assert app.dl_seek_bar.enabled is True
    assert app.dl_seek_bar.value == 0.0
    assert app.dl_time_lbl.options["text"] == "0:00 / 1:40"
    assert app._preview_after in app.root.jobs
    assert app.root.jobs[app._preview_after][0] == 100300
    assert app._preview_tick_after in app.root.jobs
    assert app.root.jobs[app._preview_tick_after][0] == 200

    # 30 秒后暂停：记录位置并停止计时器，进度条仍可拖动
    now[0] = 30.0
    app._pause_preview()
    assert app._preview_paused is True
    assert app._preview_offset == pytest.approx(30.0)
    assert app._preview_state[0] == "dl_preview_paused"
    assert app._preview_state[1]["name"] == "歌"
    assert app.preview.stops >= 1
    assert app.root.jobs == {}
    assert app._preview_tick_after is None
    assert _preview_buttons(app) == (True, False, True)
    assert app.dl_seek_bar.enabled is True
    assert app.dl_seek_bar.value == pytest.approx(0.3)
    assert app.dl_time_lbl.options["text"] == "0:30 / 1:40"

    # 暂停 10 秒后按播放：从 30 秒处续播 70 秒
    now[0] = 40.0
    app._play_selected()
    assert app.preview.calls[-1] == (wav, 30.0, 1.0)
    assert app._preview_paused is False
    assert app._preview_started_at == 40.0
    assert app._preview_state[0] == "dl_preview_playing"
    assert app.root.jobs[app._preview_after][0] == 70300
    assert app._preview_tick_after in app.root.jobs
    assert _preview_buttons(app) == (False, True, True)

    # 再播放 5 秒后暂停（累计 35 秒），再重播：从头开始
    now[0] = 45.0
    app._pause_preview()
    assert app._preview_offset == pytest.approx(35.0)
    app._replay_selected()
    assert app.preview.calls[-1] == (wav, 0.0, 1.0)
    assert app._preview_paused is False
    assert app._preview_offset == 0.0
    assert app._preview_started_at == 45.0
    assert app._preview_state[0] == "dl_preview_playing"
    assert app.root.jobs[app._preview_after][0] == 100300
    assert app.dl_seek_bar.value == 0.0
    assert app.dl_time_lbl.options["text"] == "0:00 / 1:40"

    # 播放到结尾自动停止
    token = app._preview_playing_token
    app._on_preview_timer(token)
    assert app._preview_state[0] == "dl_preview_stopped"
    assert app._preview_playing_token is None
    assert app._preview_iid is None
    assert app._preview_wav is None
    assert _preview_buttons(app) == (True, False, True)
    assert app.dl_seek_bar.enabled is False
    assert app.dl_seek_bar.value == 0.0
    assert app.dl_time_lbl.options["text"] == "0:00 / 0:00"
    assert app._preview_tick_after is None


def test_preview_buttons_and_missing_file_errors(tmp_path):
    app = _make_preview_app(tmp_path)
    app.dl_items["dl-1"]["state"] = "downloading"
    app._refresh_dl_preview_buttons()
    assert _preview_buttons(app) == (False, False, False)
    assert app.dl_seek_bar.enabled is False

    app.dl_items["dl-1"]["state"] = "trial"
    app._refresh_dl_preview_buttons()
    assert _preview_buttons(app) == (True, False, True)
    assert app.dl_seek_bar.enabled is False

    app._preview_preparing_token = 7
    app._preview_iid = "dl-1"
    app._refresh_dl_preview_buttons()
    assert _preview_buttons(app) == (False, False, False)
    assert app.dl_seek_bar.enabled is False
    app._preview_preparing_token = None
    app._preview_iid = None

    app.dl_items["dl-1"]["path"] = tmp_path / "gone.mp3"
    app._refresh_dl_preview_buttons()
    assert _preview_buttons(app) == (False, False, False)
    app._play_selected()
    assert app._preview_state[0] == "dl_preview_failed"
    assert app._preview_state[1]["msg"] == i18n.translate("zh-CN", "dl_err_preview_missing")
    assert app.preview.calls == []


def test_preview_playing_other_track_keeps_pause_enabled(tmp_path, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(appmod.time, "monotonic", lambda: now[0])
    app = _make_preview_app(tmp_path)
    other = tmp_path / "other.mp3"
    other.write_bytes(b"x")
    app.dl_items["dl-2"] = {
        "index": 2, "track": _track("2", "另一首", "手"), "state": "done",
        "progress": 100.0, "downloaded": 1, "total": 1,
        "path": tmp_path / "song.mp3", "code": "", "detail": "", "level": "hires",
    }
    app.dl_order.append("dl-2")
    app.dl_tree = FakeTree(["dl-2"])
    wav = tmp_path / "decoded.wav"
    wav.write_bytes(b"x")
    app._preview_token = 1
    app._preview_preparing_token = 1
    app._preview_iid = "dl-1"
    app.dl_items["dl-1"]["path"] = other
    app._handle_preview_ready(1, {"wav": str(wav), "duration": 100.0, "iid": "dl-1"})
    app._preview_iid = "dl-1"  # 当前选中 dl-2，但正在播放 dl-1
    app._refresh_dl_preview_buttons()
    # 播放（开始另一首）、暂停（暂停当前）、重播（重播选中另一首）均可用
    assert _preview_buttons(app) == (True, True, True)
    app._pause_preview()
    assert app._preview_state[1]["name"] == "歌"
    assert _preview_buttons(app) == (True, False, True)


def test_preview_tick_seek_and_volume(tmp_path, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(appmod.time, "monotonic", lambda: now[0])
    app = _make_preview_app(tmp_path)
    wav = tmp_path / "decoded.wav"
    wav.write_bytes(b"x")
    app._preview_token = 1
    app._preview_preparing_token = 1
    app._preview_iid = "dl-1"
    app._handle_preview_ready(1, {"wav": str(wav), "duration": 100.0, "iid": "dl-1"})
    assert app._preview_volume == 1.0

    def fire_tick():
        _ms, func = app.root.jobs.pop(app._preview_tick_after)
        func()

    # 定时刷新：12.5 秒时滑块约 0.125，时间向下取整显示 0:12
    now[0] = 12.5
    fire_tick()
    assert app.dl_seek_bar.value == pytest.approx(0.125)
    assert app.dl_time_lbl.options["text"] == "0:12 / 1:40"
    assert app._preview_tick_after in app.root.jobs

    # 拖动期间定时器不覆盖滑块和时间文字
    app.dl_seek_bar.dragging = True
    app.dl_seek_bar.set_value(0.5)
    app._on_dl_seek_drag(0.5)
    assert app.dl_time_lbl.options["text"] == "0:50 / 1:40"
    now[0] = 20.0
    fire_tick()
    assert app.dl_seek_bar.value == pytest.approx(0.5)
    assert app.dl_time_lbl.options["text"] == "0:50 / 1:40"

    # 松手跳转到 50 秒：播放中立即从目标位置续播 50 秒
    app.dl_seek_bar.dragging = False
    stops_before = app.preview.stops
    app._seek_preview(0.5)
    assert app.preview.calls[-1] == (wav, 50.0, 1.0)
    assert app.preview.stops > stops_before
    assert app._preview_offset == pytest.approx(50.0)
    assert app._preview_started_at == 20.0
    assert app.root.jobs[app._preview_after][0] == 50300
    assert app.dl_seek_bar.value == pytest.approx(0.5)
    assert app.dl_time_lbl.options["text"] == "0:50 / 1:40"

    # 音量拖动中只更新百分比，不重启播放；松手后从当前位置按新音量续播
    calls_before = len(app.preview.calls)
    app._on_dl_volume_change(0.4)
    assert app.dl_volume_pct_lbl.options["text"] == "40%"
    assert len(app.preview.calls) == calls_before
    now[0] = 25.0  # 已播放 5 秒 → 55 秒
    app._apply_dl_volume(0.4)
    assert app._preview_volume == pytest.approx(0.4)
    assert app.dl_volume_pct_lbl.options["text"] == "40%"
    assert app.preview.calls[-1] == (wav, 55.0, 0.4)
    assert app._preview_offset == pytest.approx(55.0)
    assert app._preview_started_at == 25.0
    assert app.root.jobs[app._preview_after][0] == 45300

    # 暂停后调音量不重启播放；续播时使用新音量
    now[0] = 30.0  # 55 + 5 = 60 秒
    app._pause_preview()
    assert app._preview_offset == pytest.approx(60.0)
    calls_before = len(app.preview.calls)
    app._apply_dl_volume(0.25)
    assert len(app.preview.calls) == calls_before
    assert app.dl_volume_pct_lbl.options["text"] == "25%"
    now[0] = 35.0
    app._play_selected()
    assert app.preview.calls[-1] == (wav, 60.0, 0.25)
    assert app.root.jobs[app._preview_after][0] == 40300

    # 暂停中拖动进度条只定位不播放；恢复播放时从新位置开始
    now[0] = 40.0  # 60 + 5 = 65 秒
    app._pause_preview()
    assert app._preview_offset == pytest.approx(65.0)
    calls_before = len(app.preview.calls)
    app._seek_preview(0.25)
    assert len(app.preview.calls) == calls_before
    assert app._preview_paused is True
    assert app._preview_offset == pytest.approx(25.0)
    assert app.dl_seek_bar.value == pytest.approx(0.25)
    assert app.dl_time_lbl.options["text"] == "0:25 / 1:40"
    assert app._preview_state[0] == "dl_preview_paused"
    app._play_selected()
    assert app.preview.calls[-1] == (wav, 25.0, 0.25)
    assert app._preview_state[0] == "dl_preview_playing"

    # 拖到末尾（100%）等价于停止并复位
    app._seek_preview(1.0)
    assert app._preview_state[0] == "dl_preview_stopped"
    assert app._preview_playing_token is None
    assert app._preview_wav is None
    assert app.dl_seek_bar.enabled is False
    assert app.dl_seek_bar.value == 0.0
    assert app.dl_time_lbl.options["text"] == "0:00 / 0:00"
    assert app.root.jobs == {}
    assert _preview_buttons(app) == (True, False, True)


def test_preview_volume_persists_for_next_track(tmp_path, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(appmod.time, "monotonic", lambda: now[0])
    app = _make_preview_app(tmp_path)
    wav = tmp_path / "decoded.wav"
    wav.write_bytes(b"x")
    app._apply_dl_volume(0.6)
    assert app._preview_volume == pytest.approx(0.6)
    assert app.preview.calls == []  # 空闲时调音量不触发播放
    app._preview_token = 1
    app._preview_preparing_token = 1
    app._preview_iid = "dl-1"
    app._handle_preview_ready(1, {"wav": str(wav), "duration": 100.0, "iid": "dl-1"})
    assert app.preview.calls == [(wav, 0.0, 0.6)]
    # 音量超出范围时被钳制
    app._apply_dl_volume(3.0)
    assert app._preview_volume == 1.0
    assert app.preview.calls[-1] == (wav, 0.0, 1.0)
    app._apply_dl_volume(-1.0)
    assert app._preview_volume == 0.0
    assert app.preview.calls[-1] == (wav, 0.0, 0.0)
