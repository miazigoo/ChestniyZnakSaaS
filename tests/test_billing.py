from typing import Any

import httpx
import pytest

from marking_platform.services.yookassa import HttpYooKassaGateway, YooKassaPaymentResponse
from tests.conftest import auth_headers


class FakeYooKassaGateway:
    def __init__(self) -> None:
        self.initial_calls: list[dict[str, Any]] = []
        self.recurring_calls: list[dict[str, Any]] = []

    async def create_initial_subscription_payment(
        self,
        *,
        amount_value: str,
        currency: str,
        return_url: str,
        description: str,
        metadata: dict[str, str],
        idempotence_key: str,
    ) -> YooKassaPaymentResponse:
        self.initial_calls.append(
            {
                "amount_value": amount_value,
                "currency": currency,
                "return_url": return_url,
                "description": description,
                "metadata": metadata,
                "idempotence_key": idempotence_key,
            }
        )
        return YooKassaPaymentResponse(
            provider_payment_id="yk_initial_1",
            status="pending",
            paid=False,
            amount_value=amount_value,
            currency=currency,
            confirmation_url="https://yoomoney.test/checkout/yk_initial_1",
            payment_method_id=None,
            payment_method_saved=False,
            refundable=False,
            test=True,
            raw={"id": "yk_initial_1", "status": "pending", "test": True},
        )

    async def create_recurring_payment(
        self,
        *,
        amount_value: str,
        currency: str,
        payment_method_id: str,
        description: str,
        metadata: dict[str, str],
        idempotence_key: str,
    ) -> YooKassaPaymentResponse:
        self.recurring_calls.append(
            {
                "amount_value": amount_value,
                "currency": currency,
                "payment_method_id": payment_method_id,
                "description": description,
                "metadata": metadata,
                "idempotence_key": idempotence_key,
            }
        )
        return YooKassaPaymentResponse(
            provider_payment_id="yk_recurring_1",
            status="succeeded",
            paid=True,
            amount_value=amount_value,
            currency=currency,
            confirmation_url=None,
            payment_method_id=payment_method_id,
            payment_method_saved=True,
            refundable=True,
            test=True,
            raw={"id": "yk_recurring_1", "status": "succeeded", "test": True},
        )

    async def get_payment(self, payment_id: str) -> YooKassaPaymentResponse:
        raise AssertionError(f"Unexpected get_payment call: {payment_id}")


async def _register_plant_and_login(client: httpx.AsyncClient) -> tuple[str, str]:
    registered = await client.post(
        "/api/v1/auth/register-plant",
        json={
            "organization_name": "Billing Plant",
            "owner_login": "billing-owner",
            "owner_email": "billing-owner@example.test",
            "password": "secure-pass",
        },
    )
    assert registered.status_code == 201, registered.text
    token_response = await client.post(
        "/api/v1/auth/login",
        json={"login": "billing-owner", "password": "secure-pass"},
    )
    assert token_response.status_code == 200, token_response.text
    return (
        registered.json()["data"]["organization"]["id"],
        token_response.json()["data"]["access_token"],
    )


@pytest.mark.asyncio
async def test_billing_checkout_webhook_and_recurring_charge(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plant_id, token = await _register_plant_and_login(client)
    gateway = FakeYooKassaGateway()
    monkeypatch.setattr("marking_platform.services.billing.yookassa_gateway", gateway)

    plans = await client.get("/api/v1/billing/plans", headers=auth_headers(token))
    assert plans.status_code == 200, plans.text
    assert plans.json()["data"][0]["amount_value"] == "8000.00"

    checkout = await client.post(
        "/api/v1/billing/checkout",
        headers=auth_headers(token),
        json={"plan_code": "starter_monthly", "return_url": "https://app.test/billing/return"},
    )
    assert checkout.status_code == 201, checkout.text
    checkout_data = checkout.json()["data"]
    assert checkout_data["subscription"]["status"] == "pending_payment"
    assert checkout_data["payment"]["confirmation_url"].startswith("https://yoomoney.test")
    assert gateway.initial_calls[0]["amount_value"] == "8000.00"
    assert gateway.initial_calls[0]["metadata"]["plant_id"] == plant_id

    webhook = await client.post(
        "/api/v1/billing/webhooks/yookassa",
        json={
            "type": "notification",
            "event": "payment.succeeded",
            "object": {
                "id": "yk_initial_1",
                "status": "succeeded",
                "paid": True,
                "amount": {"value": "8000.00", "currency": "RUB"},
                "payment_method": {"id": "pm_saved_1", "saved": True, "type": "bank_card"},
                "refundable": True,
                "test": True,
            },
        },
    )
    assert webhook.status_code == 200, webhook.text

    subscription = await client.get("/api/v1/billing/subscription", headers=auth_headers(token))
    assert subscription.status_code == 200, subscription.text
    subscription_data = subscription.json()["data"]
    assert subscription_data["status"] == "active"
    assert subscription_data["auto_renew"] is True
    assert subscription_data["expires_at"] is not None

    renew = await client.post(
        f"/api/v1/billing/subscription/{plant_id}/renew",
        headers=auth_headers(token),
    )
    assert renew.status_code == 200, renew.text
    assert renew.json()["data"]["provider_payment_id"] == "yk_recurring_1"
    assert gateway.recurring_calls[0]["payment_method_id"] == "pm_saved_1"


@pytest.mark.asyncio
async def test_http_yookassa_gateway_initial_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_request(
        self: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        auth: tuple[str, str],
        headers: dict[str, str],
        json: dict[str, Any] | None,
    ) -> httpx.Response:
        captured.update(
            {
                "method": method,
                "url": url,
                "auth": auth,
                "headers": headers,
                "json": json,
            }
        )
        return httpx.Response(
            200,
            json={
                "id": "yk_payload_test",
                "status": "pending",
                "paid": False,
                "amount": {"value": "8000.00", "currency": "RUB"},
                "confirmation": {"confirmation_url": "https://yoomoney.test/confirm"},
                "test": True,
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    gateway = HttpYooKassaGateway()
    gateway.settings.yookassa_shop_id = "test_shop"
    gateway.settings.yookassa_secret_key = "test_secret"

    response = await gateway.create_initial_subscription_payment(
        amount_value="8000.00",
        currency="RUB",
        return_url="https://app.test/return",
        description="Subscription",
        metadata={"plant_id": "plant_1"},
        idempotence_key="idem-1",
    )

    assert response.provider_payment_id == "yk_payload_test"
    assert captured["method"] == "POST"
    assert captured["url"].endswith("/payments")
    assert captured["auth"] == ("test_shop", "test_secret")
    assert captured["headers"]["Idempotence-Key"] == "idem-1"
    assert captured["json"]["amount"] == {"value": "8000.00", "currency": "RUB"}
    assert captured["json"]["capture"] is True
    assert captured["json"]["save_payment_method"] is True
    assert captured["json"]["confirmation"] == {
        "type": "redirect",
        "return_url": "https://app.test/return",
    }
