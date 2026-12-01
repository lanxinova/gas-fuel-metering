"""验证燃气计量与气相色谱热值跨系统血缘导出（gas-metering-lineage/v1）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.models.gas_sources import GasSource, GasType
from backend.models.gc_analyzers import GCAnalyzer
from backend.models.metering_readings import Validity
from backend.models.metering_stations import MeteringStation
from backend.services.fuel_lineage_export import SCHEMA_VERSION, compute_lineage_sha256


def _seed_station_and_gc(session_factory):
    with session_factory() as db:
        src = GasSource(
            code="SRC-001",
            name="西气东输干线气源",
            supplier="中石油",
            gas_type=GasType.PIPELINE,
        )
        db.add(src)
        db.flush()
        st1 = MeteringStation(
            code="MS-01",
            name="一号燃机进气计量站",
            source_id=src.id,
            design_pressure_kpa=3200.0,
            design_flow_min_nm3h=10000.0,
            design_flow_max_nm3h=120000.0,
            verified_until=datetime(2027, 6, 1, 0, 0, tzinfo=timezone.utc),
        )
        st2 = MeteringStation(
            code="MS-02",
            name="二号燃机进气计量站",
            source_id=src.id,
            design_pressure_kpa=3200.0,
            design_flow_min_nm3h=10000.0,
            design_flow_max_nm3h=120000.0,
            verified_until=datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc),
        )
        db.add_all([st1, st2])
        db.flush()
        gc = GCAnalyzer(
            code="GC-01",
            model="Daniel 700XA",
            station_id=st1.id,
            next_calibration_at=datetime(2027, 5, 1, 0, 0, tzinfo=timezone.utc),
        )
        db.add(gc)
        db.commit()
        return st1.id, st2.id, gc.id


def _post_metering(client, headers, station_id: int, ts: datetime, validity: str = "VALID") -> dict:
    resp = client.post(
        "/api/readings/metering",
        headers=headers,
        json={
            "station_id": station_id,
            "ts": ts.isoformat(),
            "actual_volume_rate_m3h": 2100.0,
            "gauge_pressure_kpa": 3000.0,
            "temperature_c": 22.0,
            "accumulated_volume_nm3": 500000.0,
            "validity": validity,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _post_gc(client, headers, gc_id: int, station_id: int, ts: datetime, validity: str = "VALID") -> dict:
    resp = client.post(
        "/api/readings/gc",
        headers=headers,
        json={
            "gc_id": gc_id,
            "station_id": station_id,
            "ts": ts.isoformat(),
            "ch4_pct": 94.5,
            "c2h6_pct": 3.2,
            "c3h8_pct": 0.8,
            "n2_pct": 1.0,
            "co2_pct": 0.5,
            "validity": validity,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_export_fuel_lineage_digest_and_guards(client, session_factory, operator_headers, viewer_headers):
    st1_id, st2_id, gc_id = _seed_station_and_gc(session_factory)
    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)

    m_ok = _post_metering(client, operator_headers, st1_id, t0)
    g_ok = _post_gc(client, operator_headers, gc_id, st1_id, t0 + timedelta(minutes=5))

    params = {
        "metering_reading_id": m_ok["id"],
        "gc_reading_id": g_ok["id"],
        "operator_timezone": "Asia/Shanghai",
        "time_evidence": "运行值班按中控室北京时间核对 08:00 班次记录",
    }

    # 未鉴权返回 401；错误集成密钥返回 403
    assert client.get("/api/integration/fuel-lineage/export", params=params).status_code == 401
    assert client.get(
        "/api/integration/fuel-lineage/export",
        headers={"X-Integration-Secret": "wrong-secret"},
        params=params,
    ).status_code == 403

    # 已登录只读角色可导出，且摘要可复算一致
    res = client.get("/api/integration/fuel-lineage/export", headers=viewer_headers, params=params)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["schema_version"] == SCHEMA_VERSION
    assert body["station_code"] == "MS-01"
    assert body["gas_source_code"] == "SRC-001"
    assert body["reference_condition"]["reference_temp_c"] == 20.0
    assert body["reference_condition"]["reference_pressure_kpa"] == 101.325
    assert body["gas_quality"]["lhv_kj_nm3"] == round(body["gas_quality"]["lhv_mj_nm3"] * 1000.0, 2)
    assert body["calibration_snapshots"]["metering_station"]["status"] == "VALID"
    assert body["boundary_notice"]["not_dcs_custody_settlement"] is True

    digest = body["content_sha256"]
    without_digest = {k: v for k, v in body.items() if k != "content_sha256"}
    assert compute_lineage_sha256(without_digest) == digest

    # 正确集成密钥也可调用
    res_sec = client.get(
        "/api/integration/fuel-lineage/export",
        headers={"X-Integration-Secret": "dev-integration-secret"},
        params=params,
    )
    assert res_sec.status_code == 200
    assert res_sec.json()["content_sha256"] == digest

    # 非法时区或空白时间依据拒绝 422
    assert client.get(
        "/api/integration/fuel-lineage/export",
        headers=viewer_headers,
        params={**params, "operator_timezone": "UTC+99:00"},
    ).status_code == 422
    assert client.get(
        "/api/integration/fuel-lineage/export",
        headers=viewer_headers,
        params={**params, "time_evidence": "   "},
    ).status_code == 422

    # 时间差超过容差拒绝 422
    g_late = _post_gc(client, operator_headers, gc_id, st1_id, t0 + timedelta(hours=2))
    assert client.get(
        "/api/integration/fuel-lineage/export",
        headers=viewer_headers,
        params={**params, "gc_reading_id": g_late["id"], "max_time_gap_minutes": 30},
    ).status_code == 422

    # FAULT/SUBSTITUTE 读数拒绝 409
    m_fault = _post_metering(client, operator_headers, st1_id, t0 + timedelta(minutes=2), validity=Validity.FAULT.value)
    assert client.get(
        "/api/integration/fuel-lineage/export",
        headers=viewer_headers,
        params={**params, "metering_reading_id": m_fault["id"]},
    ).status_code == 409

    # 跨站错配拒绝 409
    m_other = _post_metering(client, operator_headers, st2_id, t0)
    assert client.get(
        "/api/integration/fuel-lineage/export",
        headers=viewer_headers,
        params={**params, "metering_reading_id": m_other["id"]},
    ).status_code == 409
