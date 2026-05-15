from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from typing import Any, Protocol

import httpx

from marking_platform.config import Settings, get_settings
from marking_platform.errors import AppError


@dataclass(frozen=True)
class YooKassaPaymentResponse:
    provider_payment_id: str
    status: str
    paid: bool
    amount_value: str
    currency: str
    confirmation_url: str | None
    payment_method_id: str | None
    payment_method_saved: bool
    refundable: bool
    test: bool
    raw: dict[str, Any]


class YooKassaGateway(Protocol):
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
        pass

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
        pass

    async def get_payment(self, payment_id: str) -> YooKassaPaymentResponse:
        pass


class HttpYooKassaGateway:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _auth(self) -> tuple[str, str]:
        if not self.settings.yookassa_shop_id or not self.settings.yookassa_secret_key:
            raise AppError(
                "billing_provider_not_configured", "YooKassa credentials are not configured"
            )
        return self.settings.yookassa_shop_id, self.settings.yookassa_secret_key

    def _headers(self, idempotence_key: str | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if idempotence_key:
            headers["Idempotence-Key"] = idempotence_key
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        idempotence_key: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.request(
                method,
                f"{self.settings.yookassa_api_url}{path}",
                auth=self._auth(),
                headers=self._headers(idempotence_key),
                json=payload,
            )
        if response.status_code >= 400:
            raise AppError(
                "billing_provider_error",
                "YooKassa request failed",
                response.status_code,
                {"body": response.text},
            )
        data = response.json()
        if not isinstance(data, dict):
            raise AppError("billing_provider_error", "Unexpected YooKassa response")
        return data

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
        payload = {
            "amount": {"value": amount_value, "currency": currency},
            "capture": True,
            "confirmation": {"type": "redirect", "return_url": return_url},
            "description": description,
            "save_payment_method": True,
            "metadata": metadata,
        }
        return parse_payment_response(
            await self._request(
                "POST", "/payments", idempotence_key=idempotence_key, payload=payload
            )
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
        payload = {
            "amount": {"value": amount_value, "currency": currency},
            "capture": True,
            "payment_method_id": payment_method_id,
            "description": description,
            "metadata": metadata,
        }
        return parse_payment_response(
            await self._request(
                "POST", "/payments", idempotence_key=idempotence_key, payload=payload
            )
        )

    async def get_payment(self, payment_id: str) -> YooKassaPaymentResponse:
        return parse_payment_response(await self._request("GET", f"/payments/{payment_id}"))


def parse_payment_response(payload: dict[str, Any]) -> YooKassaPaymentResponse:
    amount = payload.get("amount") or {}
    confirmation = payload.get("confirmation") or {}
    payment_method = payload.get("payment_method") or {}
    return YooKassaPaymentResponse(
        provider_payment_id=str(payload["id"]),
        status=str(payload["status"]),
        paid=bool(payload.get("paid", False)),
        amount_value=str(amount.get("value", "0.00")),
        currency=str(amount.get("currency", "RUB")),
        confirmation_url=confirmation.get("confirmation_url"),
        payment_method_id=payment_method.get("id"),
        payment_method_saved=bool(payment_method.get("saved", False)),
        refundable=bool(payload.get("refundable", False)),
        test=bool(payload.get("test", False)),
        raw=payload,
    )


yookassa_gateway: YooKassaGateway = HttpYooKassaGateway()


YOOKASSA_WEBHOOK_NETWORKS = (
    "185.71.76.0/27",
    "185.71.77.0/27",
    "77.75.153.0/25",
    "77.75.154.128/25",
    "77.75.156.11/32",
    "77.75.156.35/32",
    "2a02:5180::/32",
)


def verify_yookassa_webhook_ip(client_ip: str) -> bool:
    try:
        ip = ip_address(client_ip)
    except ValueError:
        return False
    return any(ip in ip_network(network) for network in YOOKASSA_WEBHOOK_NETWORKS)
