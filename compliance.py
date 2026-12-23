"""compliance.py — 5 条合规规则检查 + 来源记录（provenance）读写。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, Sequence

from analyzer import (
    MediaInfo, SpectrumResult,
    UpsampleVerdict, analyze_upsampling,
    probe_media, round_half_up, sha256_file,
)

BITRATE_MAX = {"mp3": 192, "ogg_vorbis": 208}
BITRATE_MIN = 128
MAX_SAMPLE_RATE = 48000
TOOL_VERSION = "0.1.0"


class RuleId(str, Enum):
    FORMAT = "FORMAT"
    BITRATE_MAX = "BITRATE_MAX"
    SAMPLE_RATE_MAX = "SAMPLE_RATE_MAX"
    BITRATE_MIN_OR_HIGHEST_SOURCE = "BITRATE_MIN_OR_HIGHEST_SOURCE"
    NO_UP_ENCODING = "NO_UP_ENCODING"


class RuleStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


class OverallStatus(str, Enum):
    COMPLIANT = "COMPLIANT"
    NON_COMPLIANT = "NON_COMPLIANT"
    NEEDS_REVIEW = "NEEDS_REVIEW"


@dataclass
class RuleResult:
    rule_id: RuleId
    status: RuleStatus
    summary: str
    detail: str = ""
    # 稳定编码 + 参数：界面可据此按当前语言重新生成本地化文案
    code: str = ""
    params: dict = field(default_factory=dict)


@dataclass
class ComplianceReport:
    path: Path
    info: MediaInfo
    rules: list[RuleResult]
    overall: OverallStatus
    provenance_used: bool


def overall_from(rules: Sequence[RuleResult]) -> OverallStatus:
    statuses = [r.status for r in rules]
    if RuleStatus.FAIL in statuses:
        return OverallStatus.NON_COMPLIANT
    if RuleStatus.UNKNOWN in statuses:
        return OverallStatus.NEEDS_REVIEW
    return OverallStatus.COMPLIANT


# ---------------------------------------------------------------------------
# 来源记录
# ---------------------------------------------------------------------------

def provenance_path(output: Path) -> Path:
    return output.with_name(output.name + ".provenance.json")


def load_provenance(output: Path) -> Optional[dict]:
    """读取来源记录；仅校验 schema_version，不做哈希校验。异常时返回 None。"""
    p = provenance_path(output)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return None
    return data


def write_provenance(output: Path, data: dict) -> None:
    p = provenance_path(output)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# 格式判断辅助
# ---------------------------------------------------------------------------

def _container_tokens(info: MediaInfo) -> set[str]:
    return {t.strip().lower() for t in info.container.split(",") if t.strip()}


def _ext(info: MediaInfo) -> str:
    return info.path.suffix.lower()


def is_mp3(info: MediaInfo) -> bool:
    return _ext(info) == ".mp3" and "mp3" in _container_tokens(info) and info.codec == "mp3"


def is_ogg_vorbis(info: MediaInfo) -> bool:
    return _ext(info) == ".ogg" and "ogg" in _container_tokens(info) and info.codec == "vorbis"


def format_kind(info: MediaInfo) -> Optional[str]:
    if is_mp3(info):
        return "mp3"
    if is_ogg_vorbis(info):
        return "ogg_vorbis"
    return None


# ---------------------------------------------------------------------------
# 检查
# ---------------------------------------------------------------------------

def check_file(path: Path, spec: Optional[SpectrumResult] = None) -> ComplianceReport:
    info = probe_media(path)

    raw = load_provenance(path)
    provenance_used = False
    prov: Optional[dict] = None
    if raw is not None:
        out_sha = (raw.get("output") or {}).get("sha256")
        if isinstance(out_sha, str) and out_sha == sha256_file(path):
            provenance_used = True
            prov = raw

    if spec is None:
        try:
            spec = analyze_upsampling(path, info)
        except Exception:  # noqa: BLE001
            spec = None

    rules: list[RuleResult] = [
        _check_format(info),
        _check_bitrate_max(info),
        _check_sample_rate_max(info),
        _check_bitrate_min(info, prov),
        _check_no_up_encoding(spec),
    ]
    return ComplianceReport(
        path=path,
        info=info,
        rules=rules,
        overall=overall_from(rules),
        provenance_used=provenance_used,
    )


def _check_format(info: MediaInfo) -> RuleResult:
    if is_mp3(info):
        return RuleResult(RuleId.FORMAT, RuleStatus.PASS, "MP3（.mp3，实际编码 mp3）",
                          code="format_mp3_ok")
    if is_ogg_vorbis(info):
        return RuleResult(RuleId.FORMAT, RuleStatus.PASS, "Ogg Vorbis（.ogg，实际编码 vorbis）",
                          code="format_ogg_ok")
    ext = _ext(info).lstrip(".") or "（无）"
    if _ext(info) == ".ogg":
        detail = f"扩展名 .ogg，但音频编码为 {info.codec or '（未知）'}，不是 Ogg Vorbis"
        return RuleResult(RuleId.FORMAT, RuleStatus.FAIL, "不符合 MP3 或 Ogg Vorbis", detail,
                          code="format_bad_ogg", params={"codec": info.codec or ""})
    detail = f"扩展名 .{ext} / 容器 {info.container or '（未知）'} / 编码 {info.codec or '（未知）'}，不符合 MP3 或 Ogg Vorbis"
    return RuleResult(RuleId.FORMAT, RuleStatus.FAIL, "不符合 MP3 或 Ogg Vorbis", detail,
                      code="format_bad_other",
                      params={"ext": _ext(info).lstrip("."), "container": info.container or "",
                              "codec": info.codec or ""})


def _check_bitrate_max(info: MediaInfo) -> RuleResult:
    kind = format_kind(info)
    if kind is None:
        return RuleResult(RuleId.BITRATE_MAX, RuleStatus.UNKNOWN,
                          "非 MP3/Ogg Vorbis，不适用码率上限", code="bitrate_max_na")
    cap = BITRATE_MAX[kind]
    val = info.avg_bitrate_kbps_int
    params = {"avg": info.avg_bitrate_kbps, "cap": cap}
    if val <= cap:
        return RuleResult(RuleId.BITRATE_MAX, RuleStatus.PASS,
                          f"{info.avg_bitrate_kbps:.1f} kbps ≤ {cap} kbps",
                          code="bitrate_max_pass", params=params)
    return RuleResult(RuleId.BITRATE_MAX, RuleStatus.FAIL,
                      f"实测 {info.avg_bitrate_kbps:.1f} kbps，超过上限 {cap} kbps",
                      code="bitrate_max_fail", params=params)


def _check_sample_rate_max(info: MediaInfo) -> RuleResult:
    sr = info.sample_rate
    params = {"sr": sr, "limit": MAX_SAMPLE_RATE}
    if sr <= MAX_SAMPLE_RATE:
        return RuleResult(RuleId.SAMPLE_RATE_MAX, RuleStatus.PASS,
                          f"{sr} Hz ≤ {MAX_SAMPLE_RATE} Hz",
                          code="sample_rate_max_pass", params=params)
    return RuleResult(RuleId.SAMPLE_RATE_MAX, RuleStatus.FAIL,
                      f"实测 {sr} Hz，超过 {MAX_SAMPLE_RATE} Hz",
                      code="sample_rate_max_fail", params=params)


def _check_bitrate_min(info: MediaInfo, prov: Optional[dict]) -> RuleResult:
    kind = format_kind(info)
    if kind is None:
        return RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.UNKNOWN,
                          "非 MP3/Ogg Vorbis，不适用该规则", code="bitrate_min_na")
    val = info.avg_bitrate_kbps_int
    if val >= BITRATE_MIN:
        return RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.PASS,
                          f"实测 {info.avg_bitrate_kbps:.1f} kbps ≥ {BITRATE_MIN} kbps，不触发兜底条款",
                          code="bitrate_min_ok",
                          params={"avg": info.avg_bitrate_kbps, "floor": BITRATE_MIN})

    # val < 128
    if prov is None:
        return RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.UNKNOWN,
                          f"低于 {BITRATE_MIN} kbps；需确认不存在 ≥128 kbps 的源且这是最高质量源",
                          code="bitrate_min_unknown_no_record", params={"floor": BITRATE_MIN})

    src = prov["source"]
    src_lossless = bool(src.get("lossless", False))
    src_avg_int = round_half_up(float(src.get("avg_bitrate_kbps", 0)))
    if src_lossless or src_avg_int >= BITRATE_MIN:
        return RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.FAIL,
                          "来源质量达到 128 kbps 以上，输出却低于 128 kbps",
                          code="bitrate_min_fail_source_higher", params={"floor": BITRATE_MIN})

    confirmed = bool((prov.get("conversion") or {}).get("source_is_highest_confirmed", False))
    if confirmed:
        return RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.PASS,
                          "源本身低于 128 kbps；用户已确认其为最高可用源，按兜底条款通过",
                          code="bitrate_min_pass_confirmed", params={"floor": BITRATE_MIN})
    return RuleResult(RuleId.BITRATE_MIN_OR_HIGHEST_SOURCE, RuleStatus.UNKNOWN,
                      "源低于 128 kbps，但尚未确认它是最高可用源",
                      code="bitrate_min_unknown_unconfirmed", params={"floor": BITRATE_MIN})


def _check_no_up_encoding(spec: Optional[SpectrumResult]) -> RuleResult:
    """依据升频检查结论判定，不使用来源记录。"""
    if spec is None:
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.UNKNOWN,
                          "升频检查：无法完成分析（音频过短、近乎静音或无法解码），"
                          "无法判断是否升频",
                          code="no_up_unknown_unanalyzable")

    cutoff = spec.cutoff_khz
    verdict = spec.verdict

    if verdict is UpsampleVerdict.STANDARD_RATE:
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.PASS,
                          "升频检查：标准采样率（≤48 kHz），不涉及采样率升频",
                          code="no_up_pass_standard")
    if verdict is UpsampleVerdict.NO_EVIDENCE:
        params = {"cutoff": cutoff if cutoff is not None else 0.0}
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.PASS,
                          f"升频检查：未发现明显升频迹象（实测带宽约 {params['cutoff']:.1f} kHz）",
                          code="no_up_pass_no_evidence", params=params)
    if verdict is UpsampleVerdict.SUSPECTED_44_OR_LOWER:
        params = {"cutoff": cutoff if cutoff is not None else 0.0}
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.FAIL,
                          f"升频检查：高度疑似由 44.1 kHz 或更低规格升频"
                          f"（实测带宽约 {params['cutoff']:.1f} kHz）",
                          code="no_up_fail_suspect44", params=params)
    if verdict is UpsampleVerdict.SUSPECTED_48:
        params = {"cutoff": cutoff if cutoff is not None else 0.0}
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.FAIL,
                          f"升频检查：疑似由 48 kHz 来源升频"
                          f"（实测带宽约 {params['cutoff']:.1f} kHz）",
                          code="no_up_fail_suspect48", params=params)

    # UNCERTAIN：有实测带宽说明是带宽介于中间，否则说明分析未能完成
    if cutoff is None:
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.UNKNOWN,
                          "升频检查：无法完成分析（音频过短、近乎静音或无法解码），"
                          "无法判断是否升频",
                          code="no_up_unknown_unanalyzable")
    return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.UNKNOWN,
                      f"升频检查：无法确定是否存在升频（实测带宽约 {cutoff:.1f} kHz）",
                      code="no_up_unknown_uncertain", params={"cutoff": cutoff})
