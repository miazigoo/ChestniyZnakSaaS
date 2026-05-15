from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from marking_platform.models import AuditLog


class AuditSink(Protocol):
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
        pass


class DatabaseAuditSink:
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
        session.add(
            AuditLog(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                actor_device_id=actor_device_id,
                action=action,
                object_type=object_type,
                object_id=object_id,
                payload_json=payload,
            )
        )


audit_sink: AuditSink = DatabaseAuditSink()
