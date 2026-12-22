"""compliance.py — 5 条合规规则检查 + 来源记录（provenance）读写。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, Sequence

from analyzer import MediaInfo, probe_media, round_half_up, sha256_file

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

def check_file(path: Path) -> ComplianceReport:
    info = probe_media(path)

    raw = load_provenance(path)
    provenance_used = False
    prov: Optional[dict] = None
    if raw is not None:
        out_sha = (raw.get("output") or {}).get("sha256")
        if isinstance(out_sha, str) and out_sha == sha256_file(path):
            provenance_used = True
            prov = raw

    rules: list[RuleResult] = [
        _check_format(info),
        _check_bitrate_max(info),
        _check_sample_rate_max(info),
        _check_bitrate_min(info, prov),
        _check_no_up_encoding(info, prov),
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


def _check_no_up_encoding(info: MediaInfo, prov: Optional[dict]) -> RuleResult:
    if prov is None:
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.UNKNOWN,
                          "没有有效来源记录，成品本身无法证明是否由较低码率或采样率转码而来；"
                          "请使用本工具转换以生成来源记录", code="no_up_unknown_no_record")

    src = prov["source"]
    src_sr = int(src.get("sample_rate", 0))
    src_lossless = bool(src.get("lossless", False))
    src_avg_int = round_half_up(float(src.get("avg_bitrate_kbps", 0)))
    out_sr = info.sample_rate
    out_avg_int = info.avg_bitrate_kbps_int

    if out_sr > src_sr:
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.FAIL,
                          f"输出采样率 {out_sr} Hz 高于来源 {src_sr} Hz（上采样）",
                          code="no_up_fail_sample_rate",
                          params={"out_sr": out_sr, "src_sr": src_sr})

    if (not src_lossless) and out_avg_int > src_avg_int:
        return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.FAIL,
                          f"输出码率 {out_avg_int} kbps 高于有损来源 {src_avg_int} kbps（向上编码）",
                          code="no_up_fail_bitrate",
                          params={"out_avg": out_avg_int, "src_avg": src_avg_int})

    src_desc = "无损" if src_lossless else f"{src_avg_int} kbps"
    return RuleResult(RuleId.NO_UP_ENCODING, RuleStatus.PASS,
                      f"来源 {src_sr} Hz / {src_desc} → 输出 {out_sr} Hz / "
                      f"{info.avg_bitrate_kbps:.1f} kbps（有来源记录）",
                      code="no_up_pass",
                      params={"src_sr": src_sr, "src_lossless": src_lossless,
                              "src_avg": src_avg_int, "out_sr": out_sr,
                              "out_avg": info.avg_bitrate_kbps})
