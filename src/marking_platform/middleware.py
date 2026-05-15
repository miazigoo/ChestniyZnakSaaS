import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from marking_platform.config import Settings
from marking_platform.errors import error_payload


@dataclass
class RateWindow:
    window_start: int
    count: int = 0


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=()"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings
        self.windows: dict[str, RateWindow] = defaultdict(lambda: RateWindow(window_start=0))

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not self.settings.rate_limit_enabled:
            return await call_next(request)
        limit, window = self._limit_for_path(request.url.path)
        client_ip = request.client.host if request.client else "unknown"
        current_window = int(time.time() // window)
        key = f"{client_ip}:{request.url.path}:{current_window}"
        rate_window = self.windows[key]
        if rate_window.window_start != current_window:
            rate_window.window_start = current_window
            rate_window.count = 0
        rate_window.count += 1
        self._cleanup_old_windows(current_window)
        if rate_window.count > limit:
            return JSONResponse(
                status_code=429,
                content=error_payload("rate_limited", "Too many requests"),
                headers={"Retry-After": str(window)},
            )
        return await call_next(request)

    def _limit_for_path(self, path: str) -> tuple[int, int]:
        if path.endswith("/auth/login"):
            return 10, 60
        if path.endswith("/billing/webhooks/yookassa"):
            return 100, 60
        return self.settings.rate_limit_default_requests, self.settings.rate_limit_window_seconds

    def _cleanup_old_windows(self, current_window: int) -> None:
        stale_keys = [
            key
            for key, rate_window in self.windows.items()
            if rate_window.window_start < current_window - 2
        ]
        for key in stale_keys:
            self.windows.pop(key, None)
