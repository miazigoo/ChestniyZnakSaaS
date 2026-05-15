from dataclasses import dataclass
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
    def create_initial_subscription_payment(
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

    def create_recurring_payment(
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

    def get_payment(self, payment_id: str) -> YooKassaPaymentResponse:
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

    def _request(
        self,
        method: str,
        path: str,
        *,
        idempotence_key: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = httpx.request(
            method,
            f"{self.settings.yookassa_api_url}{path}",
            auth=self._auth(),
            headers=self._headers(idempotence_key),
            json=payload,
            timeout=20.0,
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

    def create_initial_subscription_payment(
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
            self._request("POST", "/payments", idempotence_key=idempotence_key, payload=payload)
        )

    def create_recurring_payment(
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
            self._request("POST", "/payments", idempotence_key=idempotence_key, payload=payload)
        )

    def get_payment(self, payment_id: str) -> YooKassaPaymentResponse:
        return parse_payment_response(self._request("GET", f"/payments/{payment_id}"))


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
