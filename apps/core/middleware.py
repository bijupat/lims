"""Request id, security headers, and per-request tenant isolation."""

import uuid
from collections.abc import Callable
from contextvars import ContextVar

from django.conf import settings
from django.contrib.auth import logout
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.shortcuts import redirect
from django.urls import reverse

from apps.accounts.selectors import get_active_membership
from apps.core.models import Tenant
from apps.core.tenancy import tenant_context

request_id_var: ContextVar[str] = ContextVar("request_id", default="")

SESSION_TENANT_KEY = "tenant_id"

GetResponse = Callable[[HttpRequest], HttpResponse]


class RequestContextMiddleware:
    """Assign a server-generated request id and set security headers."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        token = request_id_var.set(uuid.uuid4().hex)
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = request_id_var.get()
            response["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                "base-uri 'self'; form-action 'self'"
            )
            response.setdefault("Cache-Control", "no-store")
            return response
        finally:
            request_id_var.reset(token)


def tenant_slug_from_host(host: str) -> str | None:
    """Return the single subdomain label in front of the base domain."""
    name = host.split(":", 1)[0].lower().rstrip(".")
    suffix = "." + settings.TENANT_BASE_DOMAIN
    if not name.endswith(suffix):
        return None
    slug = name[: -len(suffix)]
    return slug if slug and "." not in slug else None


class TenantMiddleware:
    """Resolve the lab from the subdomain and wrap the request in its context.

    Must come after AuthenticationMiddleware. Template rendering happens inside
    get_response, so lazy querysets are evaluated while the context is set.
    Streaming responses would run outside it and must set their own context.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        slug = tenant_slug_from_host(request.get_host())
        tenant = (
            Tenant.objects.filter(slug=slug, is_active=True).first() if slug else None
        )
        if tenant is None:
            return HttpResponseNotFound("Unknown laboratory.")
        request.tenant = tenant  # type: ignore[attr-defined]

        with tenant_context(tenant.pk):
            request.membership = None  # type: ignore[attr-defined]
            if request.user.is_authenticated:
                # A session cookie replayed against another subdomain is rejected.
                if request.session.get(SESSION_TENANT_KEY) != tenant.pk:
                    logout(request)
                else:
                    membership = get_active_membership(request.user.pk)
                    request.membership = membership  # type: ignore[attr-defined]

            response = self._forced_password_change(request) or self.get_response(request)
            if response.status_code >= 500:
                transaction.set_rollback(True)
        return response

    @staticmethod
    def _forced_password_change(request: HttpRequest) -> HttpResponse | None:
        user = request.user
        if not (user.is_authenticated and getattr(user, "must_change_password", False)):
            return None
        allowed = {reverse("accounts:password_change"), reverse("accounts:logout")}
        if request.path in allowed or request.path.startswith("/static/"):
            return None
        return redirect("accounts:password_change")
