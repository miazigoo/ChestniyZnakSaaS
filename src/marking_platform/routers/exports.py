from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas import DataResponse, ExportRequest
from marking_platform.serializers import EXPORT_FIELDS, model_to_dict
from marking_platform.services import exports as export_service

router = APIRouter(tags=["exports"])


@router.post(
    "/orders/{order_id}/exports", response_model=DataResponse, status_code=status.HTTP_202_ACCEPTED
)
def generate_export(
    order_id: UUID,
    payload: ExportRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    export_log, _ = export_service.build_order_mapping_csv(
        session,
        identity=identity,
        order_id=order_id,
        payload=payload,
    )
    return {"data": model_to_dict(export_log, EXPORT_FIELDS)}


@router.post("/orders/{order_id}/exports/download")
def download_generated_export(
    order_id: UUID,
    payload: ExportRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> Response:
    _, body = export_service.build_order_mapping_csv(
        session,
        identity=identity,
        order_id=order_id,
        payload=payload,
    )
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="order-{order_id}-mappings.csv"'},
    )


@router.get("/orders/{order_id}/exports", response_model=DataResponse)
def list_order_exports(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    logs = export_service.list_order_exports(session, identity=identity, order_id=order_id)
    return {"data": [model_to_dict(log, EXPORT_FIELDS) for log in logs]}
