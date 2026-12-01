"""燃气计量与气相色谱热值跨系统血缘导出契约（gas-metering-lineage/v1）。

将计量站温压补偿后的标况流量（GB/T 22634，20℃ / 101.325 kPa）与气相色谱仪组分热值
（GB/T 11062-2014，燃烧 25℃ / 计量 20℃ / 101.325 kPa 干基）打包为带双单位、
时间差约束、计量检定状态快照与 SHA-256 内容摘要的只读血缘载荷，供燃机性能系统核验试算。
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..models.gas_sources import GasSource
from ..models.gc_analyzers import GCAnalyzer
from ..models.gc_readings import GCReading
from ..models.metering_readings import MeteringReading, Validity
from ..models.metering_stations import MeteringStation
from ..services.metering_quality import as_utc

SCHEMA_VERSION = "gas-metering-lineage/v1"
REFERENCE_TEMP_C = 20.0
REFERENCE_PRESSURE_KPA = 101.325
COMBUSTION_REF_TEMP_C = 25.0

_UTC_OFFSET_RE = re.compile(r"^(?:UTC|GMT)?([+-])(\d{2}):?(\d{2})$")
_IANA_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_+-]*/[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)?$")


def validate_operator_timezone(tz_name: str) -> str:
    cleaned = tz_name.strip()
    if not cleaned or "\x00" in cleaned or len(cleaned) > 64:
        raise ValueError("operator_timezone 不能为空且不能包含非法控制字符")
    if cleaned in ("UTC", "Z", "Etc/UTC"):
        return cleaned
    offset_match = _UTC_OFFSET_RE.match(cleaned)
    if offset_match:
        hours = int(offset_match.group(2))
        minutes = int(offset_match.group(3))
        if hours > 14 or minutes >= 60 or (hours == 14 and minutes > 0):
            raise ValueError("operator_timezone 偏移量超出合法范围 [-14:00, +14:00]")
        return cleaned
    try:
        ZoneInfo(cleaned)
        return cleaned
    except ZoneInfoNotFoundError:
        # Windows 未安装 tzdata 时允许标准 IANA 命名格式（如 Asia/Shanghai）
        if _IANA_NAME_RE.match(cleaned):
            return cleaned
        raise ValueError(f"无法识别的 operator_timezone: {cleaned}")


def validate_time_evidence(evidence: str) -> str:
    cleaned = evidence.strip()
    if not cleaned or "\x00" in cleaned or len(cleaned) > 300:
        raise ValueError("time_evidence 不能为空、不能包含零字符且长度不超过 300")
    return cleaned


def _iso_utc(dt: datetime) -> str:
    return as_utc(dt).isoformat().replace("+00:00", "Z")


def compute_lineage_sha256(body_without_digest: dict[str, Any]) -> str:
    canonical = json.dumps(
        body_without_digest,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _calibration_snapshot(verified_until: datetime | None, at_utc: datetime) -> dict[str, Any]:
    if verified_until is None:
        return {"verified_until_utc": None, "status": "UNSET"}
    vu = as_utc(verified_until)
    return {
        "verified_until_utc": _iso_utc(vu),
        "status": "VALID" if vu >= at_utc else "EXPIRED",
    }


def build_fuel_lineage_export(
    *,
    metering: MeteringReading,
    gc: GCReading,
    station: MeteringStation,
    analyzer: GCAnalyzer,
    gas_source: GasSource | None,
    source_instance: str,
    operator_timezone: str,
    time_evidence: str,
    max_time_gap_minutes: int = 30,
) -> dict[str, Any]:
    tz_clean = validate_operator_timezone(operator_timezone)
    ev_clean = validate_time_evidence(time_evidence)

    m_validity = metering.validity.value if hasattr(metering.validity, "value") else str(metering.validity)
    g_validity = gc.validity.value if hasattr(gc.validity, "value") else str(gc.validity)
    if m_validity != Validity.VALID.value:
        raise PermissionError(f"计量读数 #{metering.id} 状态为 {m_validity}，仅 VALID 读数允许导出血缘")
    if g_validity != Validity.VALID.value:
        raise PermissionError(f"气相色谱读数 #{gc.id} 状态为 {g_validity}，仅 VALID 读数允许导出血缘")

    if gc.station_id is not None and gc.station_id != metering.station_id:
        raise PermissionError("气相色谱读数绑定计量站与目标计量读数所属站不一致")

    m_ts = as_utc(metering.ts)
    g_ts = as_utc(gc.ts)
    gap_seconds = round(abs((m_ts - g_ts).total_seconds()), 3)
    if gap_seconds > max_time_gap_minutes * 60:
        raise ValueError(
            f"计量读数与色谱读数时间差为 {gap_seconds:.1f}s，超过允许上限 {max_time_gap_minutes} 分钟"
        )

    nm3h = float(metering.normal_volume_rate_nm3h)
    lhv_mj = float(gc.lhv_mj_nm3)
    hhv_mj = float(gc.hhv_mj_nm3)
    wobbe_mj = float(gc.wobbe_mj_nm3)
    density = float(gc.density_kg_nm3)

    if nm3h <= 0:
        raise ValueError("标况体积流量必须大于 0")
    if lhv_mj <= 0 or wobbe_mj <= 0:
        raise ValueError("气相色谱低位热值与沃泊指数必须大于 0")

    lhv_kj = round(lhv_mj * 1000.0, 2)
    hhv_kj = round(hhv_mj * 1000.0, 2)
    wobbe_kj = round(wobbe_mj * 1000.0, 2)
    energy_mw_th = round(nm3h * lhv_mj / 3600.0, 4)

    body: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source_system": "gas-fuel-metering",
        "source_instance": source_instance,
        "station_code": station.code,
        "station_name": station.name,
        "gas_source_code": gas_source.code if gas_source else None,
        "gc_analyzer_code": analyzer.code,
        "metering_reading_id": metering.id,
        "gc_reading_id": gc.id,
        "metering_ts_utc": _iso_utc(m_ts),
        "gc_ts_utc": _iso_utc(g_ts),
        "time_gap_seconds": gap_seconds,
        "operator_timezone": tz_clean,
        "time_evidence": ev_clean,
        "reference_condition": {
            "reference_temp_c": REFERENCE_TEMP_C,
            "reference_pressure_kpa": REFERENCE_PRESSURE_KPA,
            "combustion_ref_temp_c": COMBUSTION_REF_TEMP_C,
            "humidity_basis": "dry",
            "standard_code": "GB/T 11062-2014 & GB/T 22634",
        },
        "metering": {
            "actual_volume_rate_m3h": round(float(metering.actual_volume_rate_m3h), 3),
            "normal_volume_rate_nm3h": round(nm3h, 3),
            "absolute_pressure_kpa": round(float(metering.pressure_kpa), 2),
            "temperature_c": round(float(metering.temperature_c), 2),
            "source": metering.source.value if hasattr(metering.source, "value") else str(metering.source),
            "validity": m_validity,
        },
        "gas_quality": {
            "lhv_mj_nm3": round(lhv_mj, 3),
            "lhv_kj_nm3": lhv_kj,
            "hhv_mj_nm3": round(hhv_mj, 3),
            "hhv_kj_nm3": hhv_kj,
            "wobbe_mj_nm3": round(wobbe_mj, 3),
            "wobbe_kj_nm3": wobbe_kj,
            "density_kg_nm3": round(density, 4),
            "ch4_pct": round(float(gc.ch4_pct), 4),
            "validity": g_validity,
        },
        "thermal_input_mw": energy_mw_th,
        "calibration_snapshots": {
            "metering_station": _calibration_snapshot(station.verified_until, m_ts),
            "gc_analyzer": _calibration_snapshot(analyzer.next_calibration_at, g_ts),
        },
        "boundary_notice": {
            "is_simulated_or_offline_export": True,
            "not_dcs_custody_settlement": True,
            "note": "仅作跨系统能效情景核验血缘依据，不作为贸易交接或在线 DCS 闭环控制信号。",
        },
    }
    digest = compute_lineage_sha256(body)
    return {**body, "content_sha256": digest}
