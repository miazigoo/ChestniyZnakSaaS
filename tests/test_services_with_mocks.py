from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity
from marking_platform.schemas import ProductCreateRequest
from marking_platform.services import auth as auth_service
from marking_platform.services import core as core_service


class RecordingAuditSink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def record(
        self,
        session: Session,
        *,
        organization_id: UUID,
        action: str,
        object_type: str,
        object_id: UUID | None,
        actor_user_id: UUID | None,
        actor_device_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.events.append(
            {
                "organization_id": organization_id,
                "action": action,
                "object_type": object_type,
                "object_id": object_id,
                "actor_user_id": actor_user_id,
                "actor_device_id": actor_device_id,
                "payload": payload,
            }
        )


def test_product_creation_records_audit_with_mock_sink(
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
) -> None:
    organization, user = auth_service.register_organization(
        db_session,
        organization_type="plant",
        organization_name="Plant Mock",
        owner_login="mock-owner",
        owner_email="mock-owner@example.test",
        password="secure-pass",
    )
    recorder = RecordingAuditSink()
    monkeypatch.setattr(core_service, "audit_sink", recorder)
    identity = Identity(
        user_id=user.id,
        org_id=organization.id,
        org_type="plant",
        role="plant_owner",
        scopes=["*"],
    )

    product = core_service.create_product(
        db_session,
        identity=identity,
        payload=ProductCreateRequest(sku="MOCK-SKU", name="Mock product"),
    )

    assert product.sku == "MOCK-SKU"
    assert recorder.events == [
        {
            "organization_id": organization.id,
            "action": "product.created",
            "object_type": "product",
            "object_id": product.id,
            "actor_user_id": user.id,
            "actor_device_id": None,
            "payload": None,
        }
    ]
