"""netease.py — 网易云音乐分享链接解析、接口请求与音频下载。

接口与加密逻辑参考 MusicHelper 附带的 NeteaseCloudMusicApi（node/）：
- 歌单：POST /api/v6/playlist/detail + /weapi/v3/song/detail
- 歌曲链接：POST /eapi/song/enhance/player/url/v1（歌单固定模式 2，默认请求 hires，可指定所选音质 level）
本模块不依赖 tkinter，便于单元测试。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import parse_qs, quote, urlparse

import requests
from Crypto.Cipher import AES
from Crypto.PublicKey import RSA

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
WEAPI_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36 Edg/116.0.1938.69"
)

API_PLAYLIST_DETAIL = "https://music.163.com/api/v6/playlist/detail"
API_SONG_DETAIL = "https://music.163.com/api/v3/song/detail"
WEAPI_SONG_DETAIL = "https://music.163.com/weapi/v3/song/detail"
API_SONG_URL_V1 = "https://interface.music.163.com/eapi/song/enhance/player/url/v1"

_IV = b"0102030405060708"
_PRESET_KEY = b"0CoJUm6Qyw8W8jud"
_EAPI_KEY = b"e82ckenh8dichen8"
_BASE62 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_RSA_PUBLIC_KEY = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDgtQn2JZ34ZC28NWYpAUd98iZ37BUrX/aKzmFbt7clFSs6sXqHauqKWqdtLkF2KexO40H1YTX8z2lSgBBOAxLsvaklV8k4cBFK9snQXE9/DDaFt6Rr7iVZMldczhC0JNgTz+SHXT6CBHuX3e9SdB1Ua44oncaTWz7OBGLbCiK45wIDAQAB\n"
    "-----END PUBLIC KEY-----"
)
_RSA_KEY = RSA.import_key(_RSA_PUBLIC_KEY)

# 同时支持分享文案里省略 https:// 的 163cn.tv / music.163.com 链接
_URL_RE = re.compile(
    r"(?:https?://)?(?:[A-Za-z0-9-]+\.)*(?:music\.163\.com|163cn\.tv|163\.cn)/"
    r"[A-Za-z0-9\-._~:/?#@!$&*+,;=%\[\]()]+",
    re.IGNORECASE,
)
_MAX_DETAIL_BATCH = 500
_DOWNLOAD_CHUNK = 64 * 1024


class NeteaseError(Exception):
    """统一的网易云/下载异常；code 用于界面多语言映射。"""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass(frozen=True)
class ShareLink:
    kind: str  # "song" | "playlist"
    id: str
    url: str


@dataclass(frozen=True)
class Track:
    id: str
    name: str
    artists: str
    album: str = ""
    duration_ms: int = 0


@dataclass(frozen=True)
class PlaylistInfo:
    id: str
    name: str
    tracks: list[Track]


@dataclass(frozen=True)
class SongUrl:
    url: str
    ext: str
    br: int = 0
    size: int = 0
    level: str = ""
    trial: bool = False


@dataclass(frozen=True)
class DownloadedTrack:
    path: Path
    song: SongUrl


# --------------------------------------------------------------------------- 加密
def _aes_encrypt(data: bytes, mode: str, key: bytes, iv: Optional[bytes]) -> bytes:
    pad_len = 16 - (len(data) % 16)
    padded = data + bytes([pad_len]) * pad_len
    if mode == "cbc":
        cipher = AES.new(key, AES.MODE_CBC, iv)
    else:
        cipher = AES.new(key, AES.MODE_ECB)
    return cipher.encrypt(padded)


def _aes_decrypt(data: bytes, key: bytes) -> bytes:
    cipher = AES.new(key, AES.MODE_ECB)
    raw = cipher.decrypt(data)
    if not raw:
        return raw
    pad_len = raw[-1]
    if 1 <= pad_len <= 16 and raw.endswith(bytes([pad_len]) * pad_len):
        return raw[:-pad_len]
    return raw


def weapi_encrypt(obj: dict) -> dict[str, str]:
    """参考 node/util/crypto.js 的 weapi 加密。"""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    secret = bytes(ord(_BASE62[b % 62]) for b in os.urandom(16))
    first = _aes_encrypt(text.encode("utf-8"), "cbc", _PRESET_KEY, _IV)
    params = _aes_encrypt(base64.b64encode(first), "cbc", secret, _IV)
    rev = secret[::-1]
    padded = b"\x00" * (128 - len(rev)) + rev
    enc_sec_key = pow(int.from_bytes(padded, "big"), _RSA_KEY.e, _RSA_KEY.n).to_bytes(128, "big").hex()
    return {
        "params": base64.b64encode(params).decode("ascii"),
        "encSecKey": enc_sec_key,
    }


def eapi_encrypt(url: str, obj: dict) -> dict[str, str]:
    """参考 node/util/crypto.js 的 eapi 加密。"""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    message = f"nobody{url}use{text}md5forencrypt"
    digest = hashlib.md5(message.encode("utf-8")).hexdigest()
    data = f"{url}-36cd479b6b5-{text}-36cd479b6b5-{digest}"
    encrypted = _aes_encrypt(data.encode("utf-8"), "ecb", _EAPI_KEY, None)
    return {"params": encrypted.hex().upper()}


def eapi_decrypt(body: bytes) -> dict:
    """eapi 响应可能直接是 JSON，也可能经过 AES-ECB 加密。"""
    if not body:
        raise NeteaseError("api", "empty response")
    if body.lstrip().startswith((b"{", b"[")):
        return json.loads(body.decode("utf-8"))
    try:
        raw = _aes_decrypt(body, _EAPI_KEY)
        return json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        try:
            return json.loads(body.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise NeteaseError("api", "invalid response") from exc


# --------------------------------------------------------------------------- 链接解析
def _clean_url(url: str) -> str:
    return url.rstrip(".,;:!?)]}>，。；！？）】》\"'")


def _parse_music_url(url: str) -> Optional[tuple[str, str]]:
    """从 music.163.com / y.music.163.com 链接中解析 (kind, id)。"""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host != "music.163.com" and not host.endswith(".music.163.com"):
        return None
    query = parse_qs(parsed.query)
    frag = parsed.fragment or ""
    frag_path = ""
    if frag:
        fp = urlparse(frag)
        frag_path = fp.path or ""
        for key, values in parse_qs(fp.query).items():
            query.setdefault(key, values)
    path = f"{parsed.path}/{frag_path}".lower()
    song_id = (query.get("id") or [None])[0]
    kind = ""
    if "playlist" in path:
        kind = "playlist"
    elif "song" in path:
        kind = "song"
    if not song_id:
        match = re.search(r"/(song|playlist)/(\d+)", path)
        if match:
            kind, song_id = match.group(1), match.group(2)
    if not song_id or not str(song_id).isdigit() or kind not in ("song", "playlist"):
        return None
    return kind, str(song_id)


def _new_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def resolve_short_link(url: str, *, session: Optional[requests.Session] = None,
                       timeout: float = 15.0) -> tuple[str, Optional[tuple[str, str]]]:
    """跟随 163cn.tv 等短链，返回最终 URL 与解析出的 (kind, id)。"""
    sess = session or _new_session()
    try:
        resp = sess.get(url, timeout=timeout, allow_redirects=True,
                        headers={"User-Agent": USER_AGENT, "Referer": "https://music.163.com/"})
    except requests.RequestException as exc:
        raise NeteaseError("network", str(exc)) from exc
    final = str(resp.url)
    parsed = _parse_music_url(final)
    if parsed:
        return final, parsed
    text = resp.text[:300000] if resp.text else ""
    for match in re.finditer(r"https?://(?:y\.)?music\.163\.com[^\s\"'<>]+", text):
        candidate = _clean_url(match.group(0).replace("&amp;", "&"))
        parsed = _parse_music_url(candidate)
        if parsed:
            return candidate, parsed
    return final, None


def parse_share_link(text: str, *, session: Optional[requests.Session] = None,
                     timeout: float = 15.0) -> ShareLink:
    """解析网易云分享链接或分享文案，仅支持单曲与歌单。"""
    raw = (text or "").strip()
    if not raw:
        raise NeteaseError("empty")
    urls = []
    for match in _URL_RE.findall(raw):
        u = _clean_url(match)
        if not re.match(r"^https?://", u, re.IGNORECASE):
            u = "https://" + u
        urls.append(u)
    if not urls:
        raise NeteaseError("invalid_link")
    last_short_error: Optional[NeteaseError] = None
    for url in urls:
        parsed = _parse_music_url(url)
        if parsed:
            return ShareLink(parsed[0], parsed[1], url)
        host = (urlparse(url).hostname or "").lower()
        if host == "163cn.tv" or host.endswith(".163cn.tv") or host == "163.cn" or host.endswith(".163.cn"):
            try:
                final, parsed = resolve_short_link(url, session=session, timeout=timeout)
            except NeteaseError as exc:
                last_short_error = exc
                continue
            if parsed:
                return ShareLink(parsed[0], parsed[1], final)
    if last_short_error is not None:
        raise last_short_error
    raise NeteaseError("invalid_link")


# --------------------------------------------------------------------------- Cookie
def parse_cookie(text: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not text:
        return out
    raw = text.strip()
    if not raw:
        return out
    if raw.lower().startswith("cookie:"):
        raw = raw.split(":", 1)[1].strip()
    if "=" not in raw:
        out["MUSIC_U"] = raw
        return out
    for part in raw.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        if key:
            out[key] = value.strip()
    return out


def _cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(
        f"{quote(str(k), safe='')}={quote(str(v), safe='')}" for k, v in cookies.items()
    )


def _normal_cookies(cookies: dict[str, str]) -> dict[str, str]:
    out = dict(cookies)
    out.setdefault("__remember_me", "true")
    out.setdefault("_ntes_nuid", os.urandom(16).hex())
    out.setdefault("NMTID", os.urandom(16).hex())
    if not out.get("MUSIC_U") and not out.get("MUSIC_A"):
        out["MUSIC_A"] = ""
    return out


# --------------------------------------------------------------------------- 客户端
def _json_from_response(resp: requests.Response) -> dict:
    try:
        payload = resp.json()
    except ValueError as exc:
        raise NeteaseError("api", f"HTTP {resp.status_code}: invalid JSON") from exc
    if not isinstance(payload, dict):
        raise NeteaseError("api", "unexpected response")
    return payload


def _check_payload(payload: dict) -> dict:
    code = payload.get("code")
    if code not in (None, 200):
        msg = payload.get("message") or payload.get("msg") or ""
        detail = f"{code} {msg}".strip()
        raise NeteaseError("api", detail)
    return payload


class NeteaseClient:
    """最小化的网易云接口客户端（参考 NeteaseCloudMusicApi 的相关模块）。"""

    def __init__(self, cookie: str | dict[str, str] | None = None, timeout: float = 20.0):
        if isinstance(cookie, str) or cookie is None:
            self.cookie = parse_cookie(cookie)
        else:
            self.cookie = dict(cookie)
        self.timeout = timeout
        self.session = _new_session()

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:  # noqa: BLE001
            pass

    def _request(self, method: str, url: str, *, data: Optional[dict] = None,
                 headers: Optional[dict[str, str]] = None,
                 cookies: Optional[dict[str, str]] = None) -> requests.Response:
        h = {"User-Agent": USER_AGENT, "Referer": "https://music.163.com/"}
        if headers:
            h.update(headers)
        if cookies is not None:
            h["Cookie"] = _cookie_header(cookies)
        try:
            return self.session.request(method, url, data=data, headers=h, timeout=self.timeout)
        except requests.RequestException as exc:
            raise NeteaseError("network", str(exc)) from exc

    def _post_form_json(self, url: str, data: dict) -> dict:
        resp = self._request(
            "POST", url, data=data,
            cookies=_normal_cookies(self.cookie),
        )
        if resp.status_code >= 400:
            raise NeteaseError("api", f"HTTP {resp.status_code}")
        return _check_payload(_json_from_response(resp))

    def _weapi_post(self, url: str, data: dict) -> dict:
        cookie = dict(self.cookie)
        csrf = cookie.get("_csrf") or cookie.get("__csrf") or ""
        body = dict(data)
        body["csrf_token"] = csrf
        encrypted = weapi_encrypt(body)
        resp = self._request(
            "POST", url, data=encrypted,
            headers={"User-Agent": WEAPI_USER_AGENT},
            cookies=_normal_cookies(cookie),
        )
        if resp.status_code >= 400:
            raise NeteaseError("api", f"HTTP {resp.status_code}")
        return _check_payload(_json_from_response(resp))

    def _eapi_post(self, url_path: str, data: dict) -> dict:
        cookie = dict(self.cookie)
        header: dict[str, str] = {
            "osver": cookie.get("osver", ""),
            "deviceId": cookie.get("deviceId", ""),
            "appver": cookie.get("appver") or "8.10.05",
            "versioncode": cookie.get("versioncode") or "140",
            "mobilename": cookie.get("mobilename", ""),
            "buildver": cookie.get("buildver") or str(int(time.time())),
            "resolution": cookie.get("resolution") or "1920x1080",
            "__csrf": cookie.get("__csrf", ""),
            "os": cookie.get("os") or "android",
            "channel": cookie.get("channel", ""),
            "requestId": f"{int(time.time() * 1000)}_{random.randint(0, 9999):04d}",
        }
        if cookie.get("MUSIC_U"):
            header["MUSIC_U"] = cookie["MUSIC_U"]
        if cookie.get("MUSIC_A"):
            header["MUSIC_A"] = cookie["MUSIC_A"]
        payload = dict(data)
        payload["header"] = header
        params = eapi_encrypt(url_path, payload)["params"]
        url = "https://interface.music.163.com" + url_path.replace("/api/", "/eapi/", 1)
        resp = self._request(
            "POST", url, data={"params": params},
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            cookies=header,
        )
        if resp.status_code >= 400:
            raise NeteaseError("api", f"HTTP {resp.status_code}")
        return _check_payload(eapi_decrypt(resp.content))

    # ------------------------------------------------------------------ 接口
    def fetch_playlist(self, playlist_id: str) -> PlaylistInfo:
        payload = self._post_form_json(
            API_PLAYLIST_DETAIL,
            {"id": str(playlist_id), "n": 100000, "s": 8},
        )
        playlist = payload.get("playlist") or {}
        track_ids = [
            str(item.get("id")) for item in (playlist.get("trackIds") or [])
            if item.get("id") is not None
        ]
        if not track_ids:
            track_ids = [
                str(item.get("id")) for item in (playlist.get("tracks") or [])
                if item.get("id") is not None
            ]
        details = self.fetch_song_details(track_ids)
        tracks = [
            details.get(tid) or Track(id=tid, name=f"#{tid}", artists="")
            for tid in track_ids
        ]
        return PlaylistInfo(
            id=str(playlist_id),
            name=str(playlist.get("name") or ""),
            tracks=tracks,
        )

    def fetch_song_details(self, ids: Iterable[str]) -> dict[str, Track]:
        id_list = [str(i) for i in ids if str(i)]
        out: dict[str, Track] = {}
        for start in range(0, len(id_list), _MAX_DETAIL_BATCH):
            chunk = id_list[start:start + _MAX_DETAIL_BATCH]
            if not chunk:
                continue
            c = "[" + ",".join(f'{{"id":{int(i)}}}' for i in chunk) + "]"
            try:
                payload = self._weapi_post(WEAPI_SONG_DETAIL, {"c": c})
            except NeteaseError as exc:
                if exc.code != "api":
                    raise
                # 接口偶尔拒绝 weapi 时退回明文 api 接口
                payload = self._post_form_json(API_SONG_DETAIL, {"c": c})
            for song in payload.get("songs") or []:
                sid = str(song.get("id"))
                artists_list = song.get("ar") or song.get("artists") or []
                artists = ", ".join(
                    str(a.get("name")) for a in artists_list
                    if isinstance(a, dict) and a.get("name")
                )
                album_obj = song.get("al") or song.get("album") or {}
                album = str(album_obj.get("name") or "") if isinstance(album_obj, dict) else ""
                out[sid] = Track(
                    id=sid,
                    name=str(song.get("name") or f"#{sid}"),
                    artists=artists,
                    album=album,
                    duration_ms=int(song.get("dt") or song.get("duration") or 0),
                )
        return out

    def fetch_song(self, song_id: str) -> Track:
        details = self.fetch_song_details([str(song_id)])
        track = details.get(str(song_id))
        if track is None:
            raise NeteaseError("api", f"song not found: {song_id}")
        return track

    def fetch_song_url(self, song_id: str, level: str = "hires") -> SongUrl:
        data: dict = {
            "ids": f"[{song_id}]",
            "level": level,
            "encodeType": "flac",
        }
        if level == "sky":
            data["immerseType"] = "c51"
        payload = self._eapi_post("/api/song/enhance/player/url/v1", data)
        items = payload.get("data") or []
        if not items or not isinstance(items[0], dict):
            raise NeteaseError("no_url", "empty data")
        item = items[0]
        url = item.get("url")
        if not url:
            detail = str(item.get("code") or "")
            raise NeteaseError("no_url", detail)
        kind_hint = str(item.get("type") or item.get("level") or "").lower()
        ext = guess_extension(str(url), kind_hint)
        return SongUrl(
            url=str(url),
            ext=ext,
            br=int(item.get("br") or 0),
            size=int(item.get("size") or 0),
            level=str(item.get("level") or ""),
            trial=bool(item.get("freeTrialInfo")),
        )


# --------------------------------------------------------------------------- 文件名/下载
def guess_extension(url: str, kind_hint: str = "") -> str:
    hint = kind_hint.lower().strip()
    for ext in (".flac", ".mp3", ".m4a", ".wav", ".ape", ".ogg", ".aac", ".opus"):
        if hint == ext.lstrip(".") or hint.endswith(ext):
            return ext
    path = urlparse(url).path.lower()
    for ext in (".flac", ".mp3", ".m4a", ".wav", ".ape", ".ogg", ".aac", ".opus"):
        if path.endswith(ext):
            return ext
    return ".mp3"


def sanitize_filename(name: str, max_len: int = 120) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
    cleaned = cleaned.strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = "audio"
    return cleaned[:max_len].rstrip(" .") or "audio"


def make_output_path(folder: Path, track: Track, ext: str,
                     reserved: Optional[set[Path]] = None,
                     lock: Optional[threading.Lock] = None) -> Path:
    base = f"{track.name} - {track.artists}" if track.artists else track.name
    stem = sanitize_filename(base)
    if not ext.startswith("."):
        ext = "." + ext
    folder = Path(folder)

    def _locked_pick() -> Path:
        index = 1
        while True:
            suffix = "" if index == 1 else f" ({index})"
            candidate = folder / f"{stem}{suffix}{ext}"
            if not candidate.exists() and (reserved is None or candidate not in reserved):
                if reserved is not None:
                    reserved.add(candidate)
                return candidate
            index += 1

    if lock is not None:
        with lock:
            return _locked_pick()
    return _locked_pick()


def download_track(
    track: Track,
    folder: Path,
    client: NeteaseClient,
    *,
    level: str = "hires",
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    reserved: Optional[set[Path]] = None,
    lock: Optional[threading.Lock] = None,
) -> DownloadedTrack:
    """获取直链并流式下载单曲；先写 .part，完成后原子替换。"""
    if cancel_event is not None and cancel_event.is_set():
        raise NeteaseError("cancelled")
    song = client.fetch_song_url(track.id, level=level)
    folder = Path(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise NeteaseError("write", str(exc)) from exc
    dest = make_output_path(folder, track, song.ext, reserved=reserved, lock=lock)
    part = dest.with_name(dest.name + ".part")
    try:
        try:
            resp = client.session.get(
                song.url,
                headers={"User-Agent": USER_AGENT, "Referer": "https://music.163.com/"},
                stream=True,
                timeout=client.timeout,
            )
        except requests.RequestException as exc:
            raise NeteaseError("network", str(exc)) from exc
        try:
            if resp.status_code >= 400:
                raise NeteaseError("http", str(resp.status_code))
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type:
                raise NeteaseError("http", "HTML response")
            total = int(resp.headers.get("Content-Length") or song.size or 0)
            downloaded = 0
            try:
                with open(part, "wb") as fp:
                    for chunk in resp.iter_content(_DOWNLOAD_CHUNK):
                        if cancel_event is not None and cancel_event.is_set():
                            raise NeteaseError("cancelled")
                        if not chunk:
                            continue
                        fp.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb is not None:
                            progress_cb(downloaded, total)
            except requests.RequestException as exc:
                raise NeteaseError("network", str(exc)) from exc
            if downloaded <= 0:
                raise NeteaseError("network", "empty file")
            if total and downloaded < total:
                raise NeteaseError("network", "incomplete download")
        finally:
            resp.close()
        try:
            os.replace(part, dest)
        except OSError as exc:
            raise NeteaseError("write", str(exc)) from exc
        return DownloadedTrack(path=dest, song=song)
    except NeteaseError:
        if reserved is not None:
            reserved.discard(dest)
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        raise
    except OSError as exc:
        if reserved is not None:
            reserved.discard(dest)
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        raise NeteaseError("write", str(exc)) from exc
