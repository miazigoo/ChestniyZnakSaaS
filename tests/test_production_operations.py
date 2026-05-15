import httpx
import pytest

from tests.conftest import auth_headers
from tests.test_api_flow import _login, _register
from tests.test_production_hardening import _activate_partner


@pytest.mark.asyncio
async def test_product_filters_archive_rules_and_audit(client: httpx.AsyncClient) -> None:
    await _register(client, "/api/v1/auth/register-plant", "ops-owner", "Ops Plant")
    token = await _login(client, "ops-owner")
    product_a = await client.post(
        "/api/v1/products",
        headers=auth_headers(token),
        json={"sku": "OPS-A", "name": "Alpha valve"},
    )
    product_b = await client.post(
        "/api/v1/products",
        headers=auth_headers(token),
        json={"sku": "OPS-B", "name": "Beta sensor"},
    )
    assert product_a.status_code == 201, product_a.text
    assert product_b.status_code == 201, product_b.text

    filtered = await client.get(
        "/api/v1/products?search=Alpha&sort=name&order=asc",
        headers=auth_headers(token),
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["sku"] for item in filtered.json()["data"]] == ["OPS-A"]

    rule = await client.post(
        "/api/v1/packaging-rules",
        headers=auth_headers(token),
        json={
            "product_id": product_a.json()["data"]["id"],
            "package_type": "box",
            "capacity": 3,
            "allow_partial_fill": False,
        },
    )
    assert rule.status_code == 201, rule.text
    updated_rule = await client.patch(
        f"/api/v1/packaging-rules/{rule.json()['data']['id']}",
        headers=auth_headers(token),
        json={"capacity": 4},
    )
    assert updated_rule.status_code == 200, updated_rule.text
    assert updated_rule.json()["data"]["capacity"] == 4

    archived = await client.post(
        f"/api/v1/products/{product_b.json()['data']['id']}/archive",
        headers=auth_headers(token),
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["data"]["status"] == "archived"

    audit = await client.get(
        "/api/v1/audit/logs?action=product.archived",
        headers=auth_headers(token),
    )
    assert audit.status_code == 200, audit.text
    assert audit.json()["data"][0]["action"] == "product.archived"


@pytest.mark.asyncio
async def test_order_stats_package_fullness_reopen_and_package_lists(
    client: httpx.AsyncClient,
) -> None:
    supplier = await _register(
        client, "/api/v1/auth/register-supplier", "ops-supplier", "Ops Supplier"
    )
    await _register(client, "/api/v1/auth/register-plant", "ops-flow-owner", "Ops Flow Plant")
    plant_token = await _login(client, "ops-flow-owner")
    supplier_token = await _login(client, "ops-supplier")
    await _activate_partner(
        client,
        plant_token=plant_token,
        supplier_id=supplier["organization"]["id"],
        supplier_token=supplier_token,
    )
    product = await client.post(
        "/api/v1/products",
        headers=auth_headers(plant_token),
        json={"sku": "FLOW-1", "name": "Flow product"},
    )
    assert product.status_code == 201, product.text
    rule = await client.post(
        "/api/v1/packaging-rules",
        headers=auth_headers(plant_token),
        json={
            "product_id": product.json()["data"]["id"],
            "package_type": "box",
            "capacity": 2,
            "allow_partial_fill": False,
        },
    )
    assert rule.status_code == 201, rule.text
    order = await client.post(
        "/api/v1/orders",
        headers=auth_headers(plant_token),
        json={
            "order_number": "PO-OPS-1",
            "supplier_id": supplier["organization"]["id"],
            "lines": [
                {
                    "product_id": product.json()["data"]["id"],
                    "quantity": 2,
                    "required_code_quantity": 2,
                    "packaging_rule_id": rule.json()["data"]["id"],
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    order_id = order.json()["data"]["id"]
    line_id = order.json()["data"]["lines"][0]["id"]
    confirmed = await client.post(
        f"/api/v1/orders/{order_id}/confirm", headers=auth_headers(plant_token)
    )
    assert confirmed.status_code == 200, confirmed.text
    pool = await client.post(
        "/api/v1/code-pools/import",
        headers=auth_headers(plant_token),
        json={"product_id": product.json()["data"]["id"], "codes": ["FLOW-1", "FLOW-2"]},
    )
    assert pool.status_code == 202, pool.text
    reserved = await client.post(
        f"/api/v1/orders/{order_id}/reserve-codes",
        headers=auth_headers(plant_token),
        json={"lines": [{"order_line_id": line_id, "quantity": 2}]},
    )
    assert reserved.status_code == 200, reserved.text
    issued = await client.post(
        f"/api/v1/orders/{order_id}/issue-to-supplier",
        headers=auth_headers(plant_token),
    )
    assert issued.status_code == 200, issued.text
    assert issued.json()["data"]["status"] == "issued_to_supplier"

    package = await client.post(
        "/api/v1/package-units/open",
        headers=auth_headers(supplier_token),
        json={"order_id": order_id, "order_line_id": line_id, "code_value": "FLOW-BOX"},
    )
    assert package.status_code == 201, package.text
    package_id = package.json()["data"]["id"]
    scan_one = await client.post(
        f"/api/v1/package-units/{package_id}/scan",
        headers={**auth_headers(supplier_token), "Idempotency-Key": "flow-1"},
        json={"mark_code": "FLOW-1"},
    )
    assert scan_one.status_code == 200, scan_one.text
    early_close = await client.post(
        f"/api/v1/package-units/{package_id}/close",
        headers=auth_headers(supplier_token),
    )
    assert early_close.status_code == 400
    assert early_close.json()["error"]["code"] == "package_not_full"

    scan_two = await client.post(
        f"/api/v1/package-units/{package_id}/scan",
        headers={**auth_headers(supplier_token), "Idempotency-Key": "flow-2"},
        json={"mark_code": "FLOW-2"},
    )
    assert scan_two.status_code == 200, scan_two.text
    closed = await client.post(
        f"/api/v1/package-units/{package_id}/close",
        headers=auth_headers(supplier_token),
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["data"]["status"] == "closed"

    stats = await client.get(f"/api/v1/orders/{order_id}/stats", headers=auth_headers(plant_token))
    assert stats.status_code == 200, stats.text
    assert stats.json()["data"]["completion_percent"] == 100.0
    assert stats.json()["data"]["packages_closed"] == 1

    packages = await client.get(
        f"/api/v1/package-units?order_id={order_id}",
        headers=auth_headers(plant_token),
    )
    assert packages.status_code == 200, packages.text
    assert packages.json()["meta"]["count"] == 1

    items = await client.get(
        f"/api/v1/package-units/{package_id}/items",
        headers=auth_headers(plant_token),
    )
    assert items.status_code == 200, items.text
    assert len(items.json()["data"]) == 2

    reopened = await client.post(
        f"/api/v1/package-units/{package_id}/reopen",
        headers=auth_headers(plant_token),
        json={"reason": "Quality check"},
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["data"]["status"] == "reopened"
    assert reopened.json()["data"]["current_count"] == 0
