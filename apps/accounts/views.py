"""Sign-in, password change and invitation acceptance."""

from typing import Any

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy

from apps.accounts import selectors, services
from apps.audit.services import record
from apps.core.middleware import SESSION_TENANT_KEY


class LabAuthenticationForm(AuthenticationForm):
    """Only members (or invitees) of the lab on this subdomain may sign in."""

    def confirm_login_allowed(self, user: Any) -> None:
        super().confirm_login_allowed(user)
        member = selectors.get_active_membership(user.pk)
        if member is None and selectors.get_invitation(user.pk) is None:
            # Same message as a wrong password: membership elsewhere is not revealed.
            raise self.get_invalid_login_error()


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LabAuthenticationForm

    def form_valid(self, form: AuthenticationForm) -> HttpResponse:
        response = super().form_valid(form)
        self.request.session[SESSION_TENANT_KEY] = self.request.tenant.pk  # type: ignore[attr-defined]
        record(actor_id=form.get_user().pk, action="login.succeeded")
        return response

    def form_invalid(self, form: AuthenticationForm) -> HttpResponse:
        record(
            actor_id=None,
            action="login.failed",
            after={"username": str(form.data.get("username", ""))[:150]},
        )
        return super().form_invalid(form)


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("core:home")

    def form_valid(self, form: Any) -> HttpResponse:
        response = super().form_valid(form)
        user = form.user
        user.must_change_password = False
        user.save(update_fields=["must_change_password"])
        record(actor_id=user.pk, action="password.changed")
        return response


@login_required
def invitation(request: HttpRequest) -> HttpResponse:
    membership = selectors.get_invitation(request.user.pk)  # type: ignore[arg-type]
    if membership is None:
        raise Http404
    if request.method == "POST":
        try:
            services.accept_invitation(user=request.user, membership=membership)  # type: ignore[arg-type]
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            return redirect("core:home")
    return render(request, "accounts/invitation.html")
