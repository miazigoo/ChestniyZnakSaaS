from fastapi.testclient import TestClient

from tests.conftest import auth_headers


def _register(client: TestClient, path: str, login: str, name: str) -> dict:
    response = client.post(
        path,
        json={
            "organization_name": name,
            "owner_login": login,
            "owner_email": f"{login}@example.test",
            "password": "secure-pass",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _login(client: TestClient, login: str) -> str:
    response = client.post("/api/v1/auth/login", json={"login": login, "password": "secure-pass"})
    assert response.status_code == 200, response.text
    return response.json()["data"]["access_token"]


def test_full_marking_platform_flow(client: TestClient) -> None:
    _register(client, "/api/v1/auth/register-plant", "plant-owner", "Plant A")
    supplier = _register(client, "/api/v1/auth/register-supplier", "supplier-owner", "Supplier A")
    plant_token = _login(client, "plant-owner")
    supplier_token = _login(client, "supplier-owner")

    invite = client.post(
        "/api/v1/partners/invite",
        headers=auth_headers(plant_token),
        json={"supplier_id": supplier["organization"]["id"]},
    )
    assert invite.status_code == 201, invite.text
    link_id = invite.json()["data"]["id"]

    accepted = client.post(
        f"/api/v1/partners/{link_id}/accept",
        headers=auth_headers(supplier_token),
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["status"] == "active"

    product = client.post(
        "/api/v1/products",
        headers=auth_headers(plant_token),
        json={"sku": "VALVE-X", "name": "Valve X", "gtin": "04607012345678"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]

    rule = client.post(
        "/api/v1/packaging-rules",
        headers=auth_headers(plant_token),
        json={"product_id": product_id, "package_type": "box", "capacity": 2},
    )
    assert rule.status_code == 201, rule.text
    rule_id = rule.json()["data"]["id"]

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers(plant_token),
        json={
            "order_number": "PO-2026-0001",
            "supplier_id": supplier["organization"]["id"],
            "lines": [
                {
                    "product_id": product_id,
                    "quantity": 2,
                    "required_code_quantity": 2,
                    "packaging_rule_id": rule_id,
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    order_data = order.json()["data"]
    order_id = order_data["id"]
    order_line_id = order_data["lines"][0]["id"]

    confirmed = client.post(f"/api/v1/orders/{order_id}/confirm", headers=auth_headers(plant_token))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["status"] == "confirmed"

    pool = client.post(
        "/api/v1/code-pools/import",
        headers=auth_headers(plant_token),
        json={"product_id": product_id, "codes": ["010A", "010B", "010B"]},
    )
    assert pool.status_code == 202, pool.text
    assert pool.json()["data"]["total_count"] == 2

    reserved = client.post(
        f"/api/v1/orders/{order_id}/reserve-codes",
        headers=auth_headers(plant_token),
        json={"lines": [{"order_line_id": order_line_id, "quantity": 2}]},
    )
    assert reserved.status_code == 200, reserved.text
    assert reserved.json()["data"]["reserved"] == 2

    download = client.get(
        f"/api/v1/orders/{order_id}/codes/download",
        headers=auth_headers(supplier_token),
    )
    assert download.status_code == 200, download.text
    assert "010A" in download.text
    assert "010B" in download.text

    package = client.post(
        "/api/v1/package-units/open",
        headers=auth_headers(supplier_token),
        json={
            "order_id": order_id,
            "order_line_id": order_line_id,
            "package_type": "box",
            "code_value": "SSCC-BOX-1",
        },
    )
    assert package.status_code == 201, package.text
    package_id = package.json()["data"]["id"]

    first_scan = client.post(
        f"/api/v1/package-units/{package_id}/scan",
        headers={**auth_headers(supplier_token), "Idempotency-Key": "scan-1"},
        json={"mark_code": "010A"},
    )
    assert first_scan.status_code == 200, first_scan.text
    replay_scan = client.post(
        f"/api/v1/package-units/{package_id}/scan",
        headers={**auth_headers(supplier_token), "Idempotency-Key": "scan-1"},
        json={"mark_code": "010A"},
    )
    assert replay_scan.status_code == 200, replay_scan.text
    assert replay_scan.json()["data"] == first_scan.json()["data"]

    second_scan = client.post(
        f"/api/v1/package-units/{package_id}/scan",
        headers={**auth_headers(supplier_token), "Idempotency-Key": "scan-2"},
        json={"mark_code": "010B"},
    )
    assert second_scan.status_code == 200, second_scan.text
    assert second_scan.json()["data"]["is_full"] is True

    closed = client.post(
        f"/api/v1/package-units/{package_id}/close",
        headers=auth_headers(supplier_token),
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["data"]["status"] == "closed"

    exported = client.post(
        f"/api/v1/orders/{order_id}/exports/download",
        headers=auth_headers(plant_token),
        json={"include_header": True},
    )
    assert exported.status_code == 200, exported.text
    assert "mark_code;package_code" in exported.text
    assert "010A;SSCC-BOX-1" in exported.text


def test_supplier_cannot_read_unassigned_order(client: TestClient) -> None:
    plant = _register(client, "/api/v1/auth/register-plant", "plant-owner-2", "Plant B")
    supplier = _register(client, "/api/v1/auth/register-supplier", "supplier-owner-2", "Supplier B")
    other = _register(client, "/api/v1/auth/register-supplier", "supplier-owner-3", "Supplier C")
    plant_token = _login(client, "plant-owner-2")
    supplier_token = _login(client, "supplier-owner-2")
    other_token = _login(client, "supplier-owner-3")

    invite = client.post(
        "/api/v1/partners/invite",
        headers=auth_headers(plant_token),
        json={"supplier_id": supplier["organization"]["id"]},
    )
    client.post(
        f"/api/v1/partners/{invite.json()['data']['id']}/accept",
        headers=auth_headers(supplier_token),
    )
    product = client.post(
        "/api/v1/products",
        headers=auth_headers(plant_token),
        json={"sku": "SKU-1", "name": "Product"},
    ).json()["data"]
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers(plant_token),
        json={
            "order_number": "PO-ISO-1",
            "supplier_id": supplier["organization"]["id"],
            "lines": [{"product_id": product["id"], "quantity": 1, "required_code_quantity": 1}],
        },
    )
    assert order.status_code == 201, order.text

    forbidden = client.get(
        f"/api/v1/orders/{order.json()['data']['id']}",
        headers=auth_headers(other_token),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "order_not_assigned_to_supplier"
    assert plant["organization"]["type"] == "plant"
    assert other["organization"]["type"] == "supplier"
