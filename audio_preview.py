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

import numpy as np

import analyzer


class PreviewError(Exception):
    """预览失败；code 供界面做多语言映射。"""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


class AudioPreview:
    """管理临时 WAV 与系统异步播放，支持按偏移续播、音量缩放与停止。"""

    def __init__(self, ffmpeg: Optional[str] = None, temp_root: Optional[Path] = None):
        self._ffmpeg = ffmpeg
        self._temp_root = Path(temp_root) if temp_root else None
        self._owns_temp = temp_root is None
        self._current: Optional[Path] = None
        self._clip_spec: Optional[tuple] = None
        self._clip_duration = 0.0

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

    def render_clip(self, wav: Path, offset: float = 0.0,
                    volume: float = 1.0) -> tuple[Path, float]:
        """从 offset 秒起截取 WAV 并按 volume（0..1）缩放，返回 (路径, 剩余时长秒)。

        winsound 不支持原生暂停 / 跳转 / 音量；暂停续播、进度条拖动与音量
        调节都通过生成单个可覆盖的临时切片 ``{stem}-clip.wav`` 实现，
        offset 为 0 且音量满值时直接使用原始解码 WAV。
        """
        wav = Path(wav)
        offset = max(0.0, float(offset or 0.0))
        try:
            volume = max(0.0, min(1.0, float(volume)))
        except (TypeError, ValueError):
            volume = 1.0
        pct = int(round(volume * 100))
        gain = pct / 100.0
        if offset <= 0.0 and pct >= 100:
            return wav, self.wav_duration(wav)
        ms = int(round(offset * 1000))
        target = wav.parent / f"{wav.stem}-clip.wav"
        spec = (wav, ms, pct)
        if self._clip_spec == spec and target.is_file():
            return target, self._clip_duration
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
                tmp = target.with_suffix(".tmp.wav")
                wf.setpos(start)
                copied = 0
                frame_bytes = max(1, channels * width)
                try:
                    with wave.open(str(tmp), "wb") as out:
                        out.setnchannels(channels)
                        out.setsampwidth(width)
                        out.setframerate(rate)
                        # 分块复制，避免长音频暂停 / 续播 / 拖动进度时占用大量内存
                        while copied < remaining:
                            chunk = wf.readframes(min(65536, remaining - copied))
                            if not chunk:
                                break
                            frames_read = len(chunk) // frame_bytes
                            if gain < 0.999 and width == 2:
                                data = np.frombuffer(chunk, dtype="<i2").astype(np.float32) * gain
                                chunk = np.clip(np.rint(data), -32768, 32767).astype("<i2").tobytes()
                            out.writeframes(chunk)
                            copied += frames_read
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
        except PreviewError:
            raise
        except (OSError, wave.Error, EOFError) as exc:
            raise PreviewError("decode", str(exc)) from exc
        self._clip_spec = spec
        self._clip_duration = copied / float(rate)
        return target, self._clip_duration

    @staticmethod
    def _silence(ws) -> None:
        try:
            ws.PlaySound(None, 0)
        except Exception:  # noqa: BLE001
            pass

    def play(self, wav: Path, offset: float = 0.0, volume: float = 1.0) -> float:
        """播放 wav（可从 offset 秒续播、按 volume 缩放音量），返回本次播放时长秒。"""
        ws = self._winsound()
        # 先停止上一段播放，避免覆盖切片文件时仍被 winsound 占用
        self._silence(ws)
        target, remaining = self.render_clip(wav, offset, volume)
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
        self._clip_spec = None
        self._clip_duration = 0.0
        root = self._temp_root
        self._temp_root = None
        if root is not None and self._owns_temp:
            shutil.rmtree(root, ignore_errors=True)
