import threading

import pytest
from Crypto.Cipher import AES

import netease


class FakeResponse:
    def __init__(self, chunks, *, status=200, headers=None):
        self._chunks = list(chunks)
        self.status_code = status
        self.headers = headers or {}
        self.closed = False

    def iter_content(self, _size):
        yield from self._chunks

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class FakeClient:
    def __init__(self, song, response):
        self.song = song
        self.session = FakeSession(response)
        self.url_calls = []
        self.timeout = 5.0

    def fetch_song_url(self, song_id, level="hires"):
        self.url_calls.append((song_id, level))
        return self.song


def _song(**overrides):
    data = dict(
        url="https://m7.music.126.net/a/song.mp3?x=1",
        ext=".mp3",
        br=320000,
        size=4,
        level="hires",
        trial=False,
    )
    data.update(overrides)
    return netease.SongUrl(**data)


def _track(tid="1", name="测试歌曲", artists="歌手A"):
    return netease.Track(id=tid, name=name, artists=artists)


def test_parse_share_link_variants():
    cases = [
        ("https://music.163.com/song?id=123", "song", "123"),
        ("https://y.music.163.com/m/song?id=456&userid=1", "song", "456"),
        ("https://music.163.com/#/song?id=789", "song", "789"),
        ("https://music.163.com/playlist?id=3865036", "playlist", "3865036"),
        ("https://music.163.com/#/playlist?id=3865036", "playlist", "3865036"),
        ("分享Beyond的单曲《海阔天空》: https://music.163.com/song?id=347230 (来自@网易云音乐)",
         "song", "347230"),
        ("https://music.163.com/song?id=347230，复制链接", "song", "347230"),
    ]
    for text, kind, ident in cases:
        link = netease.parse_share_link(text)
        assert (link.kind, link.id) == (kind, ident)


def test_parse_share_link_supports_bare_short_link(monkeypatch):
    calls = []

    def fake_resolve(url, **_kwargs):
        calls.append(url)
        return "https://music.163.com/song?id=42", ("song", "42")

    monkeypatch.setattr(netease, "resolve_short_link", fake_resolve)
    link = netease.parse_share_link("分享单曲 163cn.tv/abc123（来自@网易云音乐）")
    assert (link.kind, link.id) == ("song", "42")
    assert calls == ["https://163cn.tv/abc123"]
    assert link.url == "https://music.163.com/song?id=42"


def test_parse_share_link_errors():
    for text, code in (("", "empty"), ("   ", "empty"),
                       ("https://example.com/song?id=1", "invalid_link"),
                       ("分享一段没有链接的文字", "invalid_link"),
                       ("https://music.163.com/song?id=abc", "invalid_link")):
        with pytest.raises(netease.NeteaseError) as exc:
            netease.parse_share_link(text)
        assert exc.value.code == code


def test_parse_share_link_short_link_network_error(monkeypatch):
    def fail(url, **_kwargs):
        raise netease.NeteaseError("network", "boom")

    monkeypatch.setattr(netease, "resolve_short_link", fail)
    with pytest.raises(netease.NeteaseError) as exc:
        netease.parse_share_link("https://163cn.tv/xxxx")
    assert exc.value.code == "network"


def test_parse_cookie_accepts_pairs_and_raw_token():
    assert netease.parse_cookie(None) == {}
    assert netease.parse_cookie("   ") == {}
    assert netease.parse_cookie("abc123") == {"MUSIC_U": "abc123"}
    parsed = netease.parse_cookie("Cookie: MUSIC_U=abc; __csrf=xyz; empty=")
    assert parsed == {"MUSIC_U": "abc", "__csrf": "xyz", "empty": ""}


def test_weapi_and_eapi_encryption_helpers():
    encrypted = netease.weapi_encrypt({"c": "[{\"id\":1}]", "csrf_token": ""})
    assert set(encrypted) == {"params", "encSecKey"}
    assert len(encrypted["encSecKey"]) == 256
    int(encrypted["encSecKey"], 16)
    raw_params = __import__("base64").b64decode(encrypted["params"])
    assert raw_params and len(raw_params) % 16 == 0

    params = netease.eapi_encrypt("/api/song/enhance/player/url/v1", {"ids": "[1]"})
    assert set(params) == {"params"}
    assert params["params"] == params["params"].upper()
    raw = bytes.fromhex(params["params"])
    plain = AES.new(netease._EAPI_KEY, AES.MODE_ECB).decrypt(raw)
    pad = plain[-1]
    text = plain[:-pad].decode("utf-8")
    prefix = "/api/song/enhance/player/url/v1-36cd479b6b5-"
    assert text.startswith(prefix)
    assert "-36cd479b6b5-" in text[len(prefix):]


def test_eapi_decrypt_accepts_plain_json_and_aes_ecb():
    assert netease.eapi_decrypt(b'{"code":200,"data":[]}') == {"code": 200, "data": []}
    raw = b'{"code":200,"data":[{"id":1}]}'
    pad_len = 16 - len(raw) % 16
    cipher = AES.new(netease._EAPI_KEY, AES.MODE_ECB)
    enc = cipher.encrypt(raw + bytes([pad_len]) * pad_len)
    assert netease.eapi_decrypt(enc) == {"code": 200, "data": [{"id": 1}]}
    with pytest.raises(netease.NeteaseError):
        netease.eapi_decrypt(b"")


def test_guess_extension_and_sanitize_filename():
    assert netease.guess_extension("https://x/a.flac?x=1", "lossless") == ".flac"
    assert netease.guess_extension("https://x/a.m4a", "mp3") == ".mp3"
    assert netease.guess_extension("https://x/noext", "") == ".mp3"
    assert netease.guess_extension("https://x/a.ogg", "") == ".ogg"

    cleaned = netease.sanitize_filename('  a/b:c*?"<>|\\d.  ')
    assert not any(ch in cleaned for ch in '\\/:*?"<>|')
    assert cleaned
    assert netease.sanitize_filename("...") == "audio"
    assert len(netease.sanitize_filename("x" * 500, max_len=20)) <= 20


def test_make_output_path_deduplicates_existing_and_reserved(tmp_path):
    track = _track()
    first = netease.make_output_path(tmp_path, track, ".mp3")
    assert first == tmp_path / "测试歌曲 - 歌手A.mp3"
    first.write_bytes(b"x")
    second = netease.make_output_path(tmp_path, track, ".mp3")
    assert second.name == "测试歌曲 - 歌手A (2).mp3"

    reserved = {second}
    lock = threading.Lock()
    third = netease.make_output_path(tmp_path, track, ".mp3", reserved=reserved, lock=lock)
    assert third.name == "测试歌曲 - 歌手A (3).mp3"
    assert third in reserved

    no_artist = netease.make_output_path(tmp_path, _track(name="Solo", artists=""), ".flac")
    assert no_artist.name == "Solo.flac"


def test_fetch_song_url_parses_trial_and_missing_url(monkeypatch):
    client = netease.NeteaseClient()
    try:
        monkeypatch.setattr(client, "_eapi_post", lambda _path, _data: {
            "code": 200,
            "data": [{
                "url": "https://x/a.flac", "type": "flac", "br": 999000,
                "size": 123, "level": "hires", "freeTrialInfo": {"start": 0, "end": 30},
            }],
        })
        got = client.fetch_song_url("1", level="hires")
        assert got.url == "https://x/a.flac"
        assert (got.ext, got.br, got.size, got.level, got.trial) == (
            ".flac", 999000, 123, "hires", True)

        monkeypatch.setattr(client, "_eapi_post", lambda _path, _data: {
            "code": 200, "data": [{"id": 1, "url": None, "code": -110}],
        })
        with pytest.raises(netease.NeteaseError) as exc:
            client.fetch_song_url("1")
        assert exc.value.code == "no_url"

        monkeypatch.setattr(client, "_eapi_post", lambda _path, _data: {"code": 200, "data": []})
        with pytest.raises(netease.NeteaseError) as exc:
            client.fetch_song_url("1")
        assert exc.value.code == "no_url"
    finally:
        client.close()


def test_fetch_song_url_passes_level_and_sky_immerse_type(monkeypatch):
    client = netease.NeteaseClient()
    try:
        captured = []

        def fake_post(_path, data):
            captured.append(dict(data))
            return {
                "code": 200,
                "data": [{
                    "url": "https://x/a.flac", "type": "flac", "br": 1000,
                    "size": 10, "level": data["level"],
                }],
            }

        monkeypatch.setattr(client, "_eapi_post", fake_post)
        got = client.fetch_song_url("1", level="jymaster")
        assert captured[-1]["level"] == "jymaster"
        assert "immerseType" not in captured[-1]
        assert got.level == "jymaster"

        client.fetch_song_url("1", level="sky")
        assert captured[-1]["level"] == "sky"
        assert captured[-1]["immerseType"] == "c51"
    finally:
        client.close()


def test_fetch_playlist_uses_track_ids_and_details(monkeypatch):
    client = netease.NeteaseClient()
    try:
        posted = []

        def fake_post(url, data):
            posted.append((url, data))
            if len(posted) == 1:
                return {
                    "code": 200,
                    "playlist": {
                        "name": "歌单",
                        "trackIds": [{"id": 11}, {"id": 22}],
                        "tracks": [{"id": 99}],
                    },
                }
            return {
                "code": 200,
                "playlist": {"name": "歌单2", "trackIds": [], "tracks": [{"id": 99}]},
            }

        monkeypatch.setattr(client, "_post_form_json", fake_post)
        monkeypatch.setattr(client, "fetch_song_details", lambda ids: {
            "11": _track("11", "A", "X"),
            "22": _track("22", "B", "Y"),
        })
        info = client.fetch_playlist("123")
        assert info.id == "123"
        assert info.name == "歌单"
        assert [t.id for t in info.tracks] == ["11", "22"]
        assert posted == [(netease.API_PLAYLIST_DETAIL, {"id": "123", "n": 100000, "s": 8})]

        monkeypatch.setattr(client, "fetch_song_details", lambda ids: {})
        fallback = client.fetch_playlist("456")
        assert [t.id for t in fallback.tracks] == ["99"]
        assert fallback.tracks[0].name == "#99"
    finally:
        client.close()


def test_fetch_song_details_parses_artists_and_duration(monkeypatch):
    client = netease.NeteaseClient()
    try:
        monkeypatch.setattr(client, "_weapi_post", lambda _url, _data: {
            "code": 200,
            "songs": [{
                "id": 7, "name": "Song", "ar": [{"name": "A"}, {"name": "B"}],
                "al": {"name": "Album"}, "dt": 12345,
            }],
        })
        out = client.fetch_song_details(["7"])
        assert out["7"].name == "Song"
        assert out["7"].artists == "A, B"
        assert out["7"].album == "Album"
        assert out["7"].duration_ms == 12345
    finally:
        client.close()


def test_download_track_streams_to_part_then_replaces(tmp_path):
    song = _song(size=4)
    response = FakeResponse([b"ab", b"cd"], headers={"Content-Length": "4"})
    client = FakeClient(song, response)
    progress = []
    reserved = set()
    result = netease.download_track(
        _track(), tmp_path, client, level="hires",
        progress_cb=lambda done, total: progress.append((done, total)),
        reserved=reserved, lock=threading.Lock(),
    )
    assert result.path == tmp_path / "测试歌曲 - 歌手A.mp3"
    assert result.path.read_bytes() == b"abcd"
    assert result.song == song
    assert client.url_calls == [("1", "hires")]
    assert progress == [(2, 4), (4, 4)]
    assert not list(tmp_path.glob("*.part"))
    assert response.closed
    assert result.path in reserved


def test_download_track_forwards_custom_level(tmp_path):
    song = _song(size=4)
    response = FakeResponse([b"abcd"], headers={"Content-Length": "4"})
    client = FakeClient(song, response)
    result = netease.download_track(_track(), tmp_path, client, level="sky")
    assert client.url_calls == [("1", "sky")]
    assert result.path.read_bytes() == b"abcd"


def test_download_track_cancel_cleans_partial_file(tmp_path):
    cancel = threading.Event()

    class CancelResponse(FakeResponse):
        def iter_content(self, _size):
            yield b"ab"
            cancel.set()
            yield b"cd"

    client = FakeClient(_song(size=4), CancelResponse([]))
    reserved = set()
    with pytest.raises(netease.NeteaseError) as exc:
        netease.download_track(
            _track(), tmp_path, client, cancel_event=cancel, reserved=reserved,
        )
    assert exc.value.code == "cancelled"
    assert list(tmp_path.iterdir()) == []
    assert reserved == set()


def test_download_track_errors_leave_no_files(tmp_path):
    client = FakeClient(_song(), FakeResponse([b"x"], status=404))
    with pytest.raises(netease.NeteaseError) as exc:
        netease.download_track(_track(), tmp_path, client)
    assert exc.value.code == "http"
    assert list(tmp_path.iterdir()) == []

    client = FakeClient(_song(), FakeResponse([]))
    with pytest.raises(netease.NeteaseError) as exc:
        netease.download_track(_track(), tmp_path, client)
    assert exc.value.code == "network"

    client = FakeClient(_song(), FakeResponse([b"<html>"], headers={"Content-Type": "text/html"}))
    with pytest.raises(netease.NeteaseError) as exc:
        netease.download_track(_track(), tmp_path, client)
    assert exc.value.code == "http"

    client = FakeClient(_song(size=10), FakeResponse([b"ab"], headers={"Content-Length": "10"}))
    with pytest.raises(netease.NeteaseError) as exc:
        netease.download_track(_track(), tmp_path, client)
    assert exc.value.code == "network"
    assert list(tmp_path.iterdir()) == []


def test_download_track_pre_cancelled_does_not_touch_network(tmp_path):
    cancel = threading.Event()
    cancel.set()
    client = FakeClient(_song(), FakeResponse([b"x"]))
    with pytest.raises(netease.NeteaseError) as exc:
        netease.download_track(_track(), tmp_path, client, cancel_event=cancel)
    assert exc.value.code == "cancelled"
    assert client.url_calls == []
