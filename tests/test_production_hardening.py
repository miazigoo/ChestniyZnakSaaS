from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import MarkCode, Subscription
from marking_platform.security import utcnow
from tests.conftest import auth_headers
from tests.test_api_flow import _login, _register


async def _activate_partner(
    client: httpx.AsyncClient,
    *,
    plant_token: str,
    supplier_id: str,
    supplier_token: str,
) -> None:
    invite = await client.post(
        "/api/v1/partners/invite",
        headers=auth_headers(plant_token),
        json={"supplier_id": supplier_id},
    )
    assert invite.status_code == 201, invite.text
    accepted = await client.post(
        f"/api/v1/partners/{invite.json()['data']['id']}/accept",
        headers=auth_headers(supplier_token),
    )
    assert accepted.status_code == 200, accepted.text


async def _create_order_with_codes(
    client: httpx.AsyncClient,
    *,
    plant_token: str,
    supplier_id: str,
) -> tuple[str, str, str]:
    product = await client.post(
        "/api/v1/products",
        headers=auth_headers(plant_token),
        json={"sku": "PROD-HARD", "name": "Hardening product"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]
    rule = await client.post(
        "/api/v1/packaging-rules",
        headers=auth_headers(plant_token),
        json={"product_id": product_id, "package_type": "box", "capacity": 2},
    )
    assert rule.status_code == 201, rule.text
    order = await client.post(
        "/api/v1/orders",
        headers=auth_headers(plant_token),
        json={
            "order_number": "PO-HARD-1",
            "supplier_id": supplier_id,
            "lines": [
                {
                    "product_id": product_id,
                    "quantity": 2,
                    "required_code_quantity": 2,
                    "packaging_rule_id": rule.json()["data"]["id"],
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    order_data = order.json()["data"]
    order_id = order_data["id"]
    line_id = order_data["lines"][0]["id"]
    confirmed = await client.post(
        f"/api/v1/orders/{order_id}/confirm", headers=auth_headers(plant_token)
    )
    assert confirmed.status_code == 200, confirmed.text
    pool = await client.post(
        "/api/v1/code-pools/import",
        headers=auth_headers(plant_token),
        json={"product_id": product_id, "codes": ["HARD-1", "HARD-2"]},
    )
    assert pool.status_code == 202, pool.text
    reserved = await client.post(
        f"/api/v1/orders/{order_id}/reserve-codes",
        headers=auth_headers(plant_token),
        json={"lines": [{"order_line_id": line_id, "quantity": 2}]},
    )
    assert reserved.status_code == 200, reserved.text
    return order_id, line_id, product_id


@pytest.mark.asyncio
async def test_expired_trial_blocks_paid_operations(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    plant = await _register(client, "/api/v1/auth/register-plant", "trial-owner", "Trial Plant")
    token = await _login(client, "trial-owner")
    subscription = await db_session.scalar(
        select(Subscription).where(Subscription.plant_id == UUID(plant["organization"]["id"]))
    )
    assert subscription is not None
    subscription.expires_at = utcnow() - timedelta(days=1)
    await db_session.commit()

    response = await client.post(
        "/api/v1/products",
        headers=auth_headers(token),
        json={"sku": "BLOCKED", "name": "Blocked product"},
    )

    assert response.status_code == 402
    assert response.json()["error"]["code"] == "subscription_inactive"


@pytest.mark.asyncio
async def test_list_products_is_paginated(client: httpx.AsyncClient) -> None:
    await _register(client, "/api/v1/auth/register-plant", "page-owner", "Paging Plant")
    token = await _login(client, "page-owner")
    for index in range(3):
        response = await client.post(
            "/api/v1/products",
            headers=auth_headers(token),
            json={"sku": f"PAGE-{index}", "name": f"Product {index}"},
        )
        assert response.status_code == 201, response.text

    page = await client.get("/api/v1/products?page=1&per_page=2", headers=auth_headers(token))

    assert page.status_code == 200, page.text
    assert len(page.json()["data"]) == 2
    assert page.json()["meta"] == {"page": 1, "per_page": 2, "count": 2}


@pytest.mark.asyncio
async def test_assign_supplier_changes_order_supplier(client: httpx.AsyncClient) -> None:
    supplier_a = await _register(
        client, "/api/v1/auth/register-supplier", "assign-supplier-a", "Supplier A"
    )
    supplier_b = await _register(
        client, "/api/v1/auth/register-supplier", "assign-supplier-b", "Supplier B"
    )
    await _register(client, "/api/v1/auth/register-plant", "assign-owner", "Assign Plant")
    plant_token = await _login(client, "assign-owner")
    supplier_a_token = await _login(client, "assign-supplier-a")
    supplier_b_token = await _login(client, "assign-supplier-b")
    await _activate_partner(
        client,
        plant_token=plant_token,
        supplier_id=supplier_a["organization"]["id"],
        supplier_token=supplier_a_token,
    )
    await _activate_partner(
        client,
        plant_token=plant_token,
        supplier_id=supplier_b["organization"]["id"],
        supplier_token=supplier_b_token,
    )
    product = (
        await client.post(
            "/api/v1/products",
            headers=auth_headers(plant_token),
            json={"sku": "ASSIGN-1", "name": "Assignable"},
        )
    ).json()["data"]
    order = await client.post(
        "/api/v1/orders",
        headers=auth_headers(plant_token),
        json={
            "order_number": "PO-ASSIGN-1",
            "supplier_id": supplier_a["organization"]["id"],
            "lines": [{"product_id": product["id"], "quantity": 1, "required_code_quantity": 1}],
        },
    )
    assert order.status_code == 201, order.text
    assigned = await client.post(
        f"/api/v1/orders/{order.json()['data']['id']}/assign-supplier",
        headers=auth_headers(plant_token),
        json={"supplier_id": supplier_b["organization"]["id"]},
    )

    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["data"]["supplier_id"] == supplier_b["organization"]["id"]


@pytest.mark.asyncio
async def test_scan_batch_reports_business_errors(client: httpx.AsyncClient) -> None:
    supplier = await _register(
        client, "/api/v1/auth/register-supplier", "batch-supplier", "Batch Supplier"
    )
    await _register(client, "/api/v1/auth/register-plant", "batch-owner", "Batch Plant")
    plant_token = await _login(client, "batch-owner")
    supplier_token = await _login(client, "batch-supplier")
    await _activate_partner(
        client,
        plant_token=plant_token,
        supplier_id=supplier["organization"]["id"],
        supplier_token=supplier_token,
    )
    order_id, line_id, _ = await _create_order_with_codes(
        client,
        plant_token=plant_token,
        supplier_id=supplier["organization"]["id"],
    )
    package = await client.post(
        "/api/v1/package-units/open",
        headers=auth_headers(supplier_token),
        json={"order_id": order_id, "order_line_id": line_id, "code_value": "BATCH-BOX"},
    )
    assert package.status_code == 201, package.text

    result = await client.post(
        f"/api/v1/package-units/{package.json()['data']['id']}/scan-batch",
        headers=auth_headers(supplier_token),
        json={
            "events": [
                {"event_id": "evt-1", "mark_code": "HARD-1"},
                {"event_id": "evt-2", "mark_code": "UNKNOWN"},
            ]
        },
    )

    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert data["accepted"] == 1
    assert data["rejected"] == 1
    assert data["results"][1]["error_code"] == "mark_code_not_found"


@pytest.mark.asyncio
async def test_export_does_not_rewrite_exported_at(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    supplier = await _register(
        client, "/api/v1/auth/register-supplier", "export-supplier", "Export Supplier"
    )
    await _register(client, "/api/v1/auth/register-plant", "export-owner", "Export Plant")
    plant_token = await _login(client, "export-owner")
    supplier_token = await _login(client, "export-supplier")
    await _activate_partner(
        client,
        plant_token=plant_token,
        supplier_id=supplier["organization"]["id"],
        supplier_token=supplier_token,
    )
    order_id, line_id, _ = await _create_order_with_codes(
        client,
        plant_token=plant_token,
        supplier_id=supplier["organization"]["id"],
    )
    package = await client.post(
        "/api/v1/package-units/open",
        headers=auth_headers(supplier_token),
        json={"order_id": order_id, "order_line_id": line_id, "code_value": "EXPORT-BOX"},
    )
    package_id = package.json()["data"]["id"]
    for event_id, code in [("export-1", "HARD-1"), ("export-2", "HARD-2")]:
        scan = await client.post(
            f"/api/v1/package-units/{package_id}/scan",
            headers={**auth_headers(supplier_token), "Idempotency-Key": event_id},
            json={"mark_code": code},
        )
        assert scan.status_code == 200, scan.text
    first_export = await client.post(
        f"/api/v1/orders/{order_id}/exports/download",
        headers=auth_headers(plant_token),
        json={"include_header": True},
    )
    assert first_export.status_code == 200, first_export.text
    first_codes = await db_session.scalars(select(MarkCode).order_by(MarkCode.normalized_code))
    first_exported_at = [code.exported_at for code in first_codes]

    second_export = await client.post(
        f"/api/v1/orders/{order_id}/exports/download",
        headers=auth_headers(plant_token),
        json={"include_header": True},
    )

    assert second_export.status_code == 200, second_export.text
    second_codes = await db_session.scalars(select(MarkCode).order_by(MarkCode.normalized_code))
    second_exported_at = [code.exported_at for code in second_codes]
    assert first_exported_at == second_exported_at
