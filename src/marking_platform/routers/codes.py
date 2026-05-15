from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas import CodePoolImportRequest, DataResponse, ReserveCodesRequest
from marking_platform.serializers import POOL_FIELDS, model_to_dict
from marking_platform.services import codes as code_service

router = APIRouter(tags=["codes"])


@router.post(
    "/code-pools/import", response_model=DataResponse, status_code=status.HTTP_202_ACCEPTED
)
def import_code_pool(
    payload: CodePoolImportRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    pool = code_service.import_code_pool(session, identity=identity, payload=payload)
    return {"data": model_to_dict(pool, POOL_FIELDS)}


@router.post("/orders/{order_id}/reserve-codes", response_model=DataResponse)
def reserve_codes(
    order_id: UUID,
    payload: ReserveCodesRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    return {
        "data": code_service.reserve_codes(
            session, identity=identity, order_id=order_id, payload=payload
        )
    }


@router.get("/orders/{order_id}/codes/download")
def download_order_codes(
    order_id: UUID,
    delimiter: str = Query(default=";"),
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> Response:
    body = code_service.download_order_codes(
        session,
        identity=identity,
        order_id=order_id,
        delimiter=delimiter,
    )
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="order-{order_id}-codes.csv"'},
    )
