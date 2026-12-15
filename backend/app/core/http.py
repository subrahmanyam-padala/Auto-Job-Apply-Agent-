import json
import logging
from collections import deque
from threading import Lock
from time import monotonic
from uuid import uuid4

from jwt import InvalidTokenError
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from backend.app.core.config import Settings
from backend.app.core.security import decode_access_token

logger = logging.getLogger("uvicorn.error")


class RequestControls:
    def __init__(self, app, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self._requests: dict[tuple[str, str], deque[float]] = {}
        self._lock = Lock()
        self._expire_at = 0.0

    def _allow(self, entry: tuple[str, str], cap: int, now: float) -> bool:
        cutoff = now - 60
        with self._lock:
            if now >= self._expire_at:
                self._requests = {key: bucket for key, bucket in self._requests.items() if bucket[-1] > cutoff}
                self._expire_at = now + 60
            bucket = self._requests.setdefault(entry, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= cap:
                return False
            bucket.append(now)
            return True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        prefix = self.settings.API_V1_PREFIX
        api_request = path.startswith(prefix + "/")
        began = monotonic()
        request_id = uuid4().hex
        status = 500

        async def add_headers(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers.setdefault("Referrer-Policy", "no-referrer")
                if api_request:
                    headers.setdefault("Cache-Control", "private, no-store")
                if path == "/":
                    headers["Content-Security-Policy"] = (
                        "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
                    )
            await send(message)

        try:
            if api_request:
                ip = scope["client"][0] if scope.get("client") else "local"
                restricted = scope["method"] == "POST" and path.rstrip("/") in {
                    f"{prefix}/auth/login", f"{prefix}/auth/register",
                }
                key, limit = ("auth", ip), self.settings.AUTH_REQUESTS_PER_MINUTE
                if not restricted:
                    identity = ip
                    scheme, _, credential = Headers(scope=scope).get("authorization", "").partition(" ")
                    if scheme.lower() == "bearer" and 0 < len(credential) < 4096:
                        try:
                            subject = decode_access_token(credential).get("sub")
                            if isinstance(subject, str) and subject:
                                identity = subject
                        except InvalidTokenError:
                            pass
                    key, limit = ("api", identity), self.settings.API_REQUESTS_PER_MINUTE
                if not self._allow(key, limit, began):
                    await JSONResponse({"detail": "Too many requests. Try again shortly."}, status_code=429,
                                       headers={"Retry-After": "60"})(scope, receive, add_headers)
                    return
            await self.app(scope, receive, add_headers)
        finally:
            if api_request:
                route = getattr(scope.get("route"), "path", "unmatched")
                logger.info(json.dumps({
                    "event": "api_request", "request_id": request_id, "method": scope["method"],
                    "route": route, "status": status, "duration_ms": round((monotonic() - began) * 1000, 1),
                }))
