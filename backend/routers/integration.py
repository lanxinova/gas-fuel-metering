"""跨系统只读血缘导出路由（供燃机性能系统核验标况流量与气相色谱热值）。"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from ..auth import DbSession, decode_token
from ..config import get_settings
from ..models.gas_sources import GasSource
from ..models.gc_analyzers import GCAnalyzer
from ..models.gc_readings import GCReading
from ..models.metering_readings import MeteringReading
from ..models.metering_stations import MeteringStation
from ..models.users import User
from ..services.integration_client import fetch_turbine_output
from ..services.fuel_lineage_export import build_fuel_lineage_export

router = APIRouter(prefix="/api/integration", tags=["integration"])


def _require_user_or_secret(
    db: DbSession,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_integration_secret: Annotated[str | None, Header(alias="X-Integration-Secret")] = None,
) -> None:
    settings = get_settings()
    if x_integration_secret is not None:
        if x_integration_secret == settings.integration_secret:
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid integration secret")

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        payload = decode_token(token)
        if payload and payload.get("sub"):
            user = db.query(User).filter(User.username == payload["sub"], User.is_active.is_(True)).first()
            if user is not None:
                return
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")


@router.get("/fuel-lineage/export")
def export_fuel_lineage(
    db: DbSession,
    _: Annotated[None, Depends(_require_user_or_secret)],
    metering_reading_id: int = Query(..., ge=1),
    gc_reading_id: int = Query(..., ge=1),
    operator_timezone: str = Query("Asia/Shanghai", min_length=1, max_length=64),
    time_evidence: str = Query(..., min_length=1, max_length=300),
    max_time_gap_minutes: int = Query(30, ge=1, le=240),
) -> dict:
    metering = db.get(MeteringReading, metering_reading_id)
    gc = db.get(GCReading, gc_reading_id)
    if metering is None or gc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="metering or gc reading not found")

    station = db.get(MeteringStation, metering.station_id)
    analyzer = db.get(GCAnalyzer, gc.gc_id)
    if station is None or analyzer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="metering station or gc analyzer not found")

    gas_source = db.get(GasSource, station.source_id) if station.source_id else None
    settings = get_settings()

    try:
        return build_fuel_lineage_export(
            metering=metering,
            gc=gc,
            station=station,
            analyzer=analyzer,
            gas_source=gas_source,
            source_instance=settings.source_instance,
            operator_timezone=operator_timezone,
            time_evidence=time_evidence,
            max_time_gap_minutes=max_time_gap_minutes,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/turbine-output")
def read_turbine_output(_: Annotated[None, Depends(_require_user_or_secret)]) -> dict:
    output = fetch_turbine_output()
    if not isinstance(output, dict) or not isinstance(output.get("turbines"), list):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "燃机出力回读失败")
    return output
