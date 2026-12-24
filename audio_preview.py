"""audio_preview.py — 下载完成音频的内置轻量预览。

用 FFmpeg 将本地音频解码为临时 WAV，再通过 Windows ``winsound`` 异步播放。
不依赖 tkinter，也不提供下载前在线试听。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Optional

import analyzer


class PreviewError(Exception):
    """预览失败；code 供界面做多语言映射。"""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


class AudioPreview:
    """管理临时 WAV 与系统异步播放，支持播放 / 暂停后按偏移续播 / 停止。"""

    def __init__(self, ffmpeg: Optional[str] = None, temp_root: Optional[Path] = None):
        self._ffmpeg = ffmpeg
        self._temp_root = Path(temp_root) if temp_root else None
        self._owns_temp = temp_root is None
        self._current: Optional[Path] = None

    # ------------------------------------------------------------------ 临时目录
    def _dir(self) -> Path:
        if self._temp_root is None:
            self._temp_root = Path(tempfile.mkdtemp(prefix="OsuAudioCheck-preview-"))
        else:
            self._temp_root.mkdir(parents=True, exist_ok=True)
        return self._temp_root

    def _ffmpeg_path(self) -> str:
        if self._ffmpeg:
            return self._ffmpeg
        try:
            self._ffmpeg = analyzer.ffmpeg_path()
        except analyzer.AudioError as exc:
            raise PreviewError("ffmpeg", str(exc)) from exc
        return self._ffmpeg

    # ------------------------------------------------------------------ 解码
    def prepare(self, source: Path) -> tuple[Path, float]:
        """把音频解码为临时 16-bit PCM WAV，返回 (wav 路径, 时长秒)。"""
        source = Path(source)
        if not source.is_file():
            raise PreviewError("missing", str(source))
        try:
            ffmpeg = self._ffmpeg_path()
        except PreviewError:
            raise
        stat = source.stat()
        key = hashlib.sha1(
            f"{source.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8", "replace")
        ).hexdigest()
        target = self._dir() / f"{key}.wav"
        if not target.is_file():
            tmp = target.with_suffix(".tmp.wav")
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(source), "-vn", "-ac", "2", "-ar", "44100",
                "-c:a", "pcm_s16le", str(tmp),
            ]
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            try:
                cp = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=flags)
            except subprocess.TimeoutExpired as exc:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
                raise PreviewError("decode", "ffmpeg timeout") from exc
            except OSError as exc:
                raise PreviewError("ffmpeg", str(exc)) from exc
            if cp.returncode != 0 or not tmp.is_file() or tmp.stat().st_size <= 44:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
                detail = cp.stderr.decode("utf-8", errors="replace").strip()[-300:]
                raise PreviewError("decode", detail or f"ffmpeg exit {cp.returncode}")
            try:
                os.replace(tmp, target)
            except OSError as exc:
                raise PreviewError("decode", str(exc)) from exc
        try:
            with wave.open(str(target), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 44100
                duration = frames / float(rate)
        except (OSError, wave.Error, EOFError) as exc:
            raise PreviewError("decode", str(exc)) from exc
        return target, duration

    # ------------------------------------------------------------------ 播放
    @staticmethod
    def _winsound():
        if os.name != "nt":
            raise PreviewError("unsupported", "winsound is only available on Windows")
        try:
            import winsound  # type: ignore
        except ImportError as exc:
            raise PreviewError("unsupported", str(exc)) from exc
        return winsound

    @staticmethod
    def wav_duration(wav: Path) -> float:
        try:
            with wave.open(str(wav), "rb") as wf:
                return wf.getnframes() / float(wf.getframerate() or 44100)
        except (OSError, wave.Error, EOFError) as exc:
            raise PreviewError("decode", str(exc)) from exc

    def slice_from(self, wav: Path, offset: float) -> tuple[Path, float]:
        """从 offset 秒开始截取 WAV 到临时文件，返回 (路径, 剩余时长秒)。

        winsound 不支持原生暂停 / 续播；暂停时记录位置，续播时从该位置起
        播放一个临时切片即可，避免重新解码源音频。
        """
        wav = Path(wav)
        offset = max(0.0, float(offset or 0.0))
        if offset <= 0.0:
            return wav, self.wav_duration(wav)
        try:
            with wave.open(str(wav), "rb") as wf:
                rate = wf.getframerate() or 44100
                channels = wf.getnchannels()
                width = wf.getsampwidth()
                total = wf.getnframes()
                start = min(total, int(offset * rate))
                remaining = total - start
                if remaining <= 0:
                    raise PreviewError("decode", "offset beyond end of audio")
                target = wav.parent / f"{wav.stem}-resume-{int(round(offset * 1000))}.wav"
                if not target.is_file():
                    tmp = target.with_suffix(".tmp.wav")
                    wf.setpos(start)
                    copied = 0
                    frame_bytes = max(1, channels * width)
                    try:
                        with wave.open(str(tmp), "wb") as out:
                            out.setnchannels(channels)
                            out.setsampwidth(width)
                            out.setframerate(rate)
                            # 分块复制，避免长音频暂停 / 续播时占用大量内存
                            while copied < remaining:
                                chunk = wf.readframes(min(65536, remaining - copied))
                                if not chunk:
                                    break
                                out.writeframes(chunk)
                                copied += len(chunk) // frame_bytes
                        if copied <= 0:
                            raise PreviewError("decode", "offset beyond end of audio")
                        os.replace(tmp, target)
                    except PreviewError:
                        raise
                    except (OSError, wave.Error) as exc:
                        raise PreviewError("decode", str(exc)) from exc
                    finally:
                        if tmp.exists():
                            try:
                                tmp.unlink()
                            except OSError:
                                pass
                    remaining = copied
                return target, remaining / float(rate)
        except PreviewError:
            raise
        except (OSError, wave.Error, EOFError) as exc:
            raise PreviewError("decode", str(exc)) from exc

    def play(self, wav: Path, offset: float = 0.0) -> float:
        """播放 wav（可从 offset 秒续播），返回本次实际播放时长秒。"""
        ws = self._winsound()
        target, remaining = self.slice_from(wav, offset)
        self._current = target
        flags = ws.SND_FILENAME | ws.SND_ASYNC | ws.SND_NODEFAULT
        try:
            ws.PlaySound(str(self._current), flags)
        except RuntimeError as exc:
            self._current = None
            raise PreviewError("play", str(exc)) from exc
        return remaining

    def stop(self) -> None:
        self._current = None
        if os.name != "nt":
            return
        try:
            import winsound  # type: ignore
        except Exception:  # noqa: BLE001
            return
        try:
            winsound.PlaySound(None, 0)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 清理
    def close(self) -> None:
        self.stop()
        root = self._temp_root
        self._temp_root = None
        if root is not None and self._owns_temp:
            shutil.rmtree(root, ignore_errors=True)
