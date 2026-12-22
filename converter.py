"""converter.py — 受规则约束的 MP3/Ogg Vorbis 转换。

只把通过全部规则验证的最终文件放进输出目录；原始文件永远不修改、不覆盖。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from analyzer import (
    AudioError,
    MediaInfo,
    ffmpeg_path,
    probe_media,
    round_half_up,
    sha256_file,
)
from compliance import (
    ComplianceReport,
    OverallStatus,
    check_file,
    write_provenance,
)

TOOL_VERSION = "0.1.0"

BITRATE_MAX = {"mp3": 192, "ogg_vorbis": 208}
BITRATE_MIN = 128
MAX_SAMPLE_RATE = 48000
OGG_GOAL_KBPS = 192

STANDARD_RATES = [48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000]

MP3_BITRATES_MPEG1 = [320, 256, 224, 192, 160, 128, 112, 96, 80, 64, 56, 48, 40, 32]
MP3_BITRATES_MPEG2 = [160, 144, 128, 112, 96, 80, 64, 56, 48, 40, 32, 24, 16, 8]
VORBIS_Q_ORDER = [6, 5, 7, 4, 8, 3, 9, 2, 10, 1, 0]

_name_lock = threading.Lock()
_reserved: set[Path] = set()


class TargetFormat(str, Enum):
    MP3 = "mp3"
    OGG_VORBIS = "ogg_vorbis"


class ConvertAction(str, Enum):
    CREATED = "created"
    SKIPPED_ALREADY_COMPLIANT = "skipped"
    SKIPPED_NOT_CONFIRMED = "skipped_unconfirmed"
    FAILED = "failed"


@dataclass
class ConvertResult:
    source: Path
    output: Optional[Path]
    action: ConvertAction
    message: str
    report: Optional[ComplianceReport] = None


_EXT = {TargetFormat.MP3: ".mp3", TargetFormat.OGG_VORBIS: ".ogg"}
_CODEC = {TargetFormat.MP3: "libmp3lame", TargetFormat.OGG_VORBIS: "libvorbis"}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _stderr_tail(cp: subprocess.CompletedProcess, limit: int = 500) -> str:
    err = (cp.stderr or b"").decode("utf-8", errors="replace").strip()
    if not err:
        err = (cp.stdout or b"").decode("utf-8", errors="replace").strip()
    if len(err) > limit:
        err = err[-limit:]
    return err or "（无输出）"


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    cp = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args],
        capture_output=True, creationflags=flags,
    )
    return cp


def _encode_base(source: Path, out_sr: int, channels: int, codec: str, bitrate_arg: list[str], out_path: Path):
    args = [
        "-i", str(source),
        "-map", "0:a:0", "-vn", "-map_metadata", "0",
        "-c:a", codec,
        *bitrate_arg,
        "-ar", str(out_sr), "-ac", str(channels),
        str(out_path),
    ]
    cp = _run_ffmpeg(args)
    if cp.returncode != 0:
        raise AudioError(f"FFmpeg 编码失败：{_stderr_tail(cp)}")


def _container_tokens(info: MediaInfo) -> set[str]:
    return {t.strip().lower() for t in info.container.split(",") if t.strip()}


def _format_matches(info: MediaInfo, target: TargetFormat) -> bool:
    ext = info.path.suffix.lower()
    if target is TargetFormat.MP3:
        return ext == ".mp3" and "mp3" in _container_tokens(info) and info.codec == "mp3"
    return ext == ".ogg" and "ogg" in _container_tokens(info) and info.codec == "vorbis"


def _choose_sample_rate(src_sr: int) -> int:
    limit = min(src_sr, MAX_SAMPLE_RATE)
    for sr in STANDARD_RATES:
        if sr <= limit:
            return sr
    raise AudioError(f"源采样率 {src_sr} Hz 过低，无法编码。")


def _channels_for(info: MediaInfo) -> int:
    return 1 if info.channels == 1 else 2


def _reserve_unique_path(dest_dir: Path, stem: str, ext: str) -> Path:
    with _name_lock:
        n = 0
        while True:
            name = f"{stem}.{ext.lstrip('.')}" if n == 0 else f"{stem} ({n}).{ext.lstrip('.')}"
            p = dest_dir / name
            if not p.exists() and p not in _reserved:
                _reserved.add(p)
                return p
            n += 1


def _release_reserved(p: Path) -> None:
    with _name_lock:
        _reserved.discard(p)


def _write_provenance_record(output: Path, out_info: MediaInfo, out_sha: str,
                             source: Path, src_info: MediaInfo, src_sha: str,
                             mode: str, target: TargetFormat, sample_rate: int,
                             target_bitrate_kbps: Optional[int],
                             fallback_used: bool, source_is_highest_confirmed: bool) -> None:
    data = {
        "schema_version": 1,
        "tool_version": TOOL_VERSION,
        "created_at": _now_iso(),
        "output": {
            "filename": output.name,
            "sha256": out_sha,
            "format": target.value,
            "sample_rate": out_info.sample_rate,
            "avg_bitrate_kbps": round(out_info.avg_bitrate_kbps, 1),
        },
        "source": {
            "filename": source.name,
            "sha256": src_sha,
            "codec": src_info.codec,
            "lossless": src_info.lossless,
            "sample_rate": src_info.sample_rate,
            "avg_bitrate_kbps": round(src_info.avg_bitrate_kbps, 1),
        },
        "conversion": {
            "mode": mode,
            "target_format": target.value,
            "sample_rate": sample_rate,
            "target_bitrate_kbps": target_bitrate_kbps,
            "fallback_used": fallback_used,
            "source_is_highest_confirmed": source_is_highest_confirmed,
        },
    }
    write_provenance(output, data)


def _mp3_bitrate(ceiling: int, out_sr: int) -> int:
    table = MP3_BITRATES_MPEG1 if out_sr in (32000, 44100, 48000) else MP3_BITRATES_MPEG2
    for kbps in table:
        if kbps <= ceiling:
            return kbps
    raise AudioError(f"找不到不超过 {ceiling} kbps 的 MP3 码率档位。")


def _vorbis_valid(m: int, floor: Optional[int], ceiling: int) -> bool:
    if m > ceiling:
        return False
    if floor is not None and m < floor:
        return False
    return True


def _vorbis_tune(source: Path, out_sr: int, channels: int,
                 floor: Optional[int], ceiling: int,
                 tmp_dir: Path, goal: Optional[int] = None) -> tuple[Path, Optional[int]]:
    """返回 (通过验证的临时 .ogg 文件, ABR 目标码率或 None)。"""
    if goal is None:
        goal = min(OGG_GOAL_KBPS, ceiling)
    target = goal
    if floor is not None:
        target = max(goal, floor)
    low_bound = floor if floor is not None else 1
    target = min(max(target, low_bound), ceiling)

    for _ in range(4):
        attempt = tmp_dir / f"attempt_abr_{target}.ogg"
        _encode_base(source, out_sr, channels, "libvorbis", ["-b:a", f"{target}k"], attempt)
        out_info = probe_media(attempt)
        m = out_info.avg_bitrate_kbps_int
        if _vorbis_valid(m, floor, ceiling):
            return attempt, target
        if m > ceiling:
            new_target = max(low_bound, target - (m - ceiling) - 2)
        else:  # floor is not None and m < floor
            new_target = min(ceiling, target + (floor - m) + 2)
        if new_target == target:
            break
        target = new_target

    # 回退 VBR 质量档
    for q in VORBIS_Q_ORDER:
        attempt = tmp_dir / f"attempt_q{q}.ogg"
        _encode_base(source, out_sr, channels, "libvorbis", ["-q:a", str(q)], attempt)
        out_info = probe_media(attempt)
        m = out_info.avg_bitrate_kbps_int
        if _vorbis_valid(m, floor, ceiling):
            return attempt, None
    raise AudioError("无法同时满足 Vorbis 的码率上下限与不上采样约束。")


def convert_one(
    source: Path,
    target: TargetFormat,
    output_dir: Optional[Path],
    *,
    source_is_highest_confirmed: bool = False,
    source_sha256: Optional[str] = None,
    sample_rate_hz: Optional[int] = None,
    bitrate_kbps: Optional[int] = None,
) -> ConvertResult:
    try:
        return _convert_one(source, target, output_dir,
                            source_is_highest_confirmed=source_is_highest_confirmed,
                            source_sha256=source_sha256,
                            sample_rate_hz=sample_rate_hz,
                            bitrate_kbps=bitrate_kbps)
    except AudioError as exc:
        return ConvertResult(source, None, ConvertAction.FAILED, str(exc))
    except Exception as exc:  # noqa: BLE001 - 批次内单文件失败不向外抛
        return ConvertResult(source, None, ConvertAction.FAILED, f"未预期错误：{exc}")


def _floor_for(src_info: MediaInfo) -> Optional[int]:
    return BITRATE_MIN if (src_info.lossless or src_info.avg_bitrate_kbps_int >= BITRATE_MIN) else None


def _ceiling_for(src_info: MediaInfo, cap: int) -> int:
    return cap if src_info.lossless else min(cap, src_info.avg_bitrate_kbps_int)


def _validate_sample_rate(sample_rate_hz: int, src_info: MediaInfo) -> Optional[str]:
    if sample_rate_hz > MAX_SAMPLE_RATE:
        return "采样率超过 48 kHz。"
    if sample_rate_hz not in STANDARD_RATES:
        return "不支持的采样率。"
    if sample_rate_hz > src_info.sample_rate:
        return f"采样率 {sample_rate_hz} Hz 高于源 {src_info.sample_rate} Hz（向上编码）。"
    return None


def _validate_bitrate(bitrate_kbps: int, src_info: MediaInfo, cap: int) -> Optional[str]:
    floor = _floor_for(src_info)
    ceiling = _ceiling_for(src_info, cap)
    if bitrate_kbps < 1:
        return "码率无效。"
    if bitrate_kbps > ceiling:
        if not src_info.lossless and bitrate_kbps > src_info.avg_bitrate_kbps_int:
            return f"码率 {bitrate_kbps} kbps 高于有损来源 {src_info.avg_bitrate_kbps_int} kbps（向上编码）。"
        return f"码率 {bitrate_kbps} kbps 超过上限 {cap} kbps。"
    if floor is not None and bitrate_kbps < floor:
        return f"码率 {bitrate_kbps} kbps 低于 {floor} kbps，但源允许更高。"
    return None


def _validate_mp3_bitrate(bitrate_kbps: int, out_sr: int, src_info: MediaInfo) -> Optional[str]:
    table = MP3_BITRATES_MPEG1 if out_sr in (32000, 44100, 48000) else MP3_BITRATES_MPEG2
    if bitrate_kbps not in table:
        return f"该采样率下不支持 {bitrate_kbps} kbps 的 MP3 码率档位。"
    return _validate_bitrate(bitrate_kbps, src_info, BITRATE_MAX["mp3"])


def _convert_one(source: Path, target: TargetFormat, output_dir: Optional[Path],
                 *, source_is_highest_confirmed: bool, source_sha256: Optional[str],
                 sample_rate_hz: Optional[int], bitrate_kbps: Optional[int]) -> ConvertResult:
    source = Path(source)
    if not source.is_file():
        return ConvertResult(source, None, ConvertAction.FAILED, "源文件不存在。")

    src_info = probe_media(source)
    fallback_used = (not src_info.lossless) and src_info.avg_bitrate_kbps_int < BITRATE_MIN

    if fallback_used and not source_is_highest_confirmed:
        return ConvertResult(source, None, ConvertAction.SKIPPED_NOT_CONFIRMED,
                             f"源低于 {BITRATE_MIN} kbps，且未确认它是最高可用源，已跳过。")

    if output_dir is None:
        dest_dir = source.parent / "converted"
    else:
        dest_dir = Path(output_dir).expanduser()
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return ConvertResult(source, None, ConvertAction.FAILED,
                             f"无法创建输出目录 {dest_dir}：{exc}")

    src_sha = source_sha256 or sha256_file(source)
    ext = _EXT[target]
    cap = BITRATE_MAX[target.value]

    copy_ok = (
        sample_rate_hz is None
        and bitrate_kbps is None
        and _format_matches(src_info, target)
        and src_info.sample_rate <= MAX_SAMPLE_RATE
        and src_info.avg_bitrate_kbps_int <= cap
    )

    # 直接复制（同格式已合规）
    if copy_ok:
        stem = source.stem
        candidate = dest_dir / f"{stem}.{ext.lstrip('.')}"
        try:
            same = candidate.resolve() == source.resolve()
        except OSError:
            same = False
        if same:
            return ConvertResult(source, None, ConvertAction.SKIPPED_ALREADY_COMPLIANT,
                                 "源文件已合规且目标路径就是源文件本身，跳过。")

        final_path = _reserve_unique_path(dest_dir, stem, ext)
        tmp_dir = Path(tempfile.mkdtemp(prefix=".audio-tool-tmp-", dir=str(dest_dir)))
        try:
            tmp_file = tmp_dir / f"copy{ext}"
            shutil.copy2(source, tmp_file)
            out_info = probe_media(tmp_file)
            out_sha = sha256_file(tmp_file)
            os.replace(tmp_file, final_path)
        except Exception:
            _release_reserved(final_path)
            raise
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        _write_provenance_record(
            output=final_path, out_info=out_info, out_sha=out_sha,
            source=source, src_info=src_info, src_sha=src_sha,
            mode="copy", target=target, sample_rate=out_info.sample_rate,
            target_bitrate_kbps=None,
            fallback_used=fallback_used,
            source_is_highest_confirmed=source_is_highest_confirmed,
        )
        report = check_file(final_path)
        if report.overall is not OverallStatus.COMPLIANT:
            final_path.unlink(missing_ok=True)
            (final_path.with_name(final_path.name + ".provenance.json")).unlink(missing_ok=True)
            _release_reserved(final_path)
            return ConvertResult(source, None, ConvertAction.FAILED, "复测不合规。")
        return ConvertResult(source, final_path, ConvertAction.CREATED, "已复制（源已合规）。", report)

    # 转码
    if sample_rate_hz is not None:
        err = _validate_sample_rate(sample_rate_hz, src_info)
        if err:
            return ConvertResult(source, None, ConvertAction.FAILED, err)
        out_sr = sample_rate_hz
    else:
        out_sr = _choose_sample_rate(src_info.sample_rate)

    channels = _channels_for(src_info)
    floor = _floor_for(src_info)
    cap = BITRATE_MAX[target.value]
    ceiling = _ceiling_for(src_info, cap)

    stem = source.stem
    final_path = _reserve_unique_path(dest_dir, stem, ext)
    tmp_dir = Path(tempfile.mkdtemp(prefix=".audio-tool-tmp-", dir=str(dest_dir)))
    target_bitrate: Optional[int] = None
    try:
        if target is TargetFormat.MP3:
            if bitrate_kbps is None:
                kbps = _mp3_bitrate(ceiling, out_sr)
            else:
                err = _validate_mp3_bitrate(bitrate_kbps, out_sr, src_info)
                if err:
                    raise AudioError(err)
                kbps = bitrate_kbps
            target_bitrate = kbps
            tmp_file = tmp_dir / "attempt.mp3"
            _encode_base(source, out_sr, channels, "libmp3lame", ["-b:a", f"{kbps}k"], tmp_file)
            out_info = probe_media(tmp_file)
            _verify_transcoded(out_info, src_info, floor=floor)
        else:
            if bitrate_kbps is None:
                goal = min(OGG_GOAL_KBPS, ceiling)
            else:
                err = _validate_bitrate(bitrate_kbps, src_info, cap)
                if err:
                    raise AudioError(err)
                goal = bitrate_kbps
            tmp_file, target_bitrate = _vorbis_tune(source, out_sr, channels, floor, ceiling, tmp_dir, goal=goal)
            out_info = probe_media(tmp_file)

        out_sha = sha256_file(tmp_file)
        os.replace(tmp_file, final_path)
    except AudioError as exc:
        _release_reserved(final_path)
        return ConvertResult(source, None, ConvertAction.FAILED, str(exc))
    except Exception:
        _release_reserved(final_path)
        raise
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    _write_provenance_record(
        output=final_path, out_info=out_info, out_sha=out_sha,
        source=source, src_info=src_info, src_sha=src_sha,
        mode="transcode", target=target, sample_rate=out_sr,
        target_bitrate_kbps=target_bitrate,
        fallback_used=fallback_used,
        source_is_highest_confirmed=source_is_highest_confirmed,
    )
    report = check_file(final_path)
    if report.overall is not OverallStatus.COMPLIANT:
        final_path.unlink(missing_ok=True)
        (final_path.with_name(final_path.name + ".provenance.json")).unlink(missing_ok=True)
        _release_reserved(final_path)
        return ConvertResult(source, None, ConvertAction.FAILED, "复测不合规：输出未通过全部规则。")

    return ConvertResult(source, final_path, ConvertAction.CREATED, "已生成。", report)


def _verify_transcoded(out_info: MediaInfo, src_info: MediaInfo, floor: Optional[int]) -> None:
    """MP3 转码后按规则校验：上限、不上采样码率、下限。不满足则抛 AudioError。"""
    if out_info.sample_rate > MAX_SAMPLE_RATE:
        raise AudioError("输出采样率超过 48 kHz。")
    if out_info.avg_bitrate_kbps_int > BITRATE_MAX["mp3"]:
        raise AudioError(f"输出码率 {out_info.avg_bitrate_kbps_int} kbps 超过 192 kbps。")
    if (not src_info.lossless) and out_info.avg_bitrate_kbps_int > src_info.avg_bitrate_kbps_int:
        raise AudioError(f"输出码率高于有损来源（{out_info.avg_bitrate_kbps_int} > {src_info.avg_bitrate_kbps_int}）。")
    if floor is not None and out_info.avg_bitrate_kbps_int < floor:
        raise AudioError(f"输出码率低于 128 kbps。")
