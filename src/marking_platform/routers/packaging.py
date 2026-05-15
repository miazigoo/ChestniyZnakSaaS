from uuid import UUID

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas import (
    AttachParentRequest,
    DataResponse,
    OpenPackageRequest,
    ScanBatchRequest,
    ScanCodeRequest,
)
from marking_platform.serializers import PACKAGE_FIELDS, model_to_dict
from marking_platform.services import packaging as packaging_service

router = APIRouter(tags=["packaging"])


@router.post(
    "/package-units/open", response_model=DataResponse, status_code=status.HTTP_201_CREATED
)
def open_package(
    payload: OpenPackageRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    package = packaging_service.open_package(session, identity=identity, payload=payload)
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}


@router.post("/package-units/{package_id}/scan", response_model=DataResponse)
def scan_code(
    package_id: UUID,
    payload: ScanCodeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    result = packaging_service.scan_code(
        session,
        identity=identity,
        package_id=package_id,
        mark_code=payload.mark_code,
        idempotency_key=idempotency_key,
    )
    return {"data": result}


@router.post("/package-units/{package_id}/scan-batch", response_model=DataResponse)
def scan_batch(
    package_id: UUID,
    payload: ScanBatchRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    accepted = 0
    rejected = 0
    for event in payload.events:
        try:
            packaging_service.scan_code(
                session,
                identity=identity,
                package_id=package_id,
                mark_code=event.mark_code,
                idempotency_key=event.event_id,
            )
            accepted += 1
        except Exception:
            rejected += 1
    package = session.get(packaging_service.PackageUnit, package_id)
    return {
        "data": {
            "accepted": accepted,
            "rejected": rejected,
            "current_count": package.current_count if package else 0,
        }
    }


@router.post("/package-units/{package_id}/close", response_model=DataResponse)
def close_package(
    package_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    package = packaging_service.close_package(session, identity=identity, package_id=package_id)
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}


@router.post("/package-units/{package_id}/attach-parent", response_model=DataResponse)
def attach_parent(
    package_id: UUID,
    payload: AttachParentRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    package = packaging_service.attach_parent(
        session,
        identity=identity,
        package_id=package_id,
        parent_package_id=payload.parent_package_id,
    )
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}
