import logging
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from config.rate_limit import enforce_rate_limit

security_logger = logging.getLogger("ife.security")


class SecurityHeadersMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", settings.CONTENT_SECURITY_POLICY)
        response.headers.setdefault("Referrer-Policy", "same-origin")
        match = request.resolver_match
        scanner = (
            match is not None
            and match.view_name in {"sales:sale-create", "sales:sale-edit"}
            and response.status_code == 200
            and request.user.is_authenticated
        )
        camera = "(self)" if scanner else "()"
        response.headers.setdefault(
            "Permissions-Policy",
            f"camera={camera}, geolocation=(), microphone=(), payment=(), usb=()",
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if response.status_code in {400, 403, 429}:
            security_logger.warning(
                "Security-relevant request outcome.",
                extra={
                    "security_event": "request_rejected",
                    "request_path": "/account/"
                    if request.path.startswith("/account/")
                    else request.path,
                    "request_method": request.method,
                    "response_status": response.status_code,
                    "actor_id": str(request.user.pk) if request.user.is_authenticated else None,
                },
            )
        return response


class EdgeAddressMiddleware:
    """Enabled only on the private upstream behind Caddy."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        from ipaddress import ip_address

        try:
            request.META["REMOTE_ADDR"] = str(ip_address(request.META.get("HTTP_X_IFE_CLIENT", "")))
        except ValueError:
            return HttpResponse(status=400)
        return self.get_response(request)


class AuthenticationRateLimitMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.method == "POST" and request.path == "/login/":
            blocked = enforce_rate_limit(
                request,
                scope="login:" + request.POST.get("username", "").strip().casefold()[:254],
                limit=settings.LOGIN_RATE_LIMIT,
                window_seconds=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
            )
            if blocked is not None:
                return blocked
            blocked = enforce_rate_limit(
                request,
                scope="login-network",
                limit=settings.LOGIN_RATE_LIMIT * 10,
                window_seconds=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
            )
            if blocked is not None:
                return blocked
        return self.get_response(request)
