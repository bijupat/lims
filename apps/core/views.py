"""Thin branch and staff views: authorise, validate, call a service."""

from collections.abc import Callable
from functools import wraps
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts import forms, selectors, services
from apps.accounts.models import Membership
from apps.accounts.permissions import Perm, can
from apps.audit.services import record
from apps.core.models import Branch
from apps.core.selectors import branches_for

View = Callable[..., HttpResponse]


def branch_view(perm: Perm) -> Callable[[View], View]:
    """404 for branches the user is not in; audited 403 for a missing permission."""

    def decorate(view: View) -> View:
        @login_required
        @wraps(view)
        def wrapper(
            request: HttpRequest, branch_id: UUID, *args: Any, **kwargs: Any
        ) -> HttpResponse:
            member: Membership | None = request.membership  # type: ignore[attr-defined]
            if member is None:
                raise Http404
            branch = get_object_or_404(branches_for(member), public_id=branch_id)
            try:
                if not can(member, perm, branch):
                    raise PermissionDenied
                return view(request, branch, *args, **kwargs)
            except PermissionDenied:
                # Recorded here, outside the service's rolled-back savepoint.
                record(
                    actor_id=member.user_id,
                    action="access.denied",
                    obj=branch,
                    branch=branch,
                    after={"path": request.path[:200], "method": request.method},
                )
                raise

        return wrapper

    return decorate


@login_required
def home(request: HttpRequest) -> HttpResponse:
    member = request.membership  # type: ignore[attr-defined]
    if member is None:
        if selectors.get_invitation(request.user.pk):  # type: ignore[arg-type]
            return redirect("accounts:invitation")
        raise Http404
    return render(request, "core/home.html", {"branches": branches_for(member)})


@branch_view(Perm.VIEW_BRANCH)
def branch_detail(request: HttpRequest, branch: Branch) -> HttpResponse:
    member = request.membership  # type: ignore[attr-defined]
    context: dict[str, Any] = {"branch": branch}
    if can(member, Perm.MANAGE_USERS, branch):
        paginator = Paginator(selectors.branch_members(branch), 50)
        context |= {
            "page": paginator.get_page(request.GET.get("page")),
            "new_user_form": forms.NewUserForm(prefix="new"),
            "invite_form": forms.InviteForm(prefix="invite"),
            "grant_form": forms.GrantRoleForm(prefix="grant"),
        }
    return render(request, "core/branch.html", context)


def _run(
    request: HttpRequest, form: forms.BootstrapForm, action: Callable, done: str
) -> None:
    """Validate, run a service and report the outcome as a message."""
    if not form.is_valid():
        messages.error(request, "Check the form: every field is required.")
        return
    try:
        action(form.cleaned_data)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, done)


@require_POST
@branch_view(Perm.MANAGE_USERS)
def add_user(request: HttpRequest, branch: Branch) -> HttpResponse:
    actor = request.membership  # type: ignore[attr-defined]
    _run(
        request,
        forms.NewUserForm(request.POST, prefix="new"),
        lambda d: services.create_lab_user(actor=actor, branch=branch, **d),
        "User created. They must change the password at first sign-in.",
    )
    return redirect("core:branch", branch.public_id)


@require_POST
@branch_view(Perm.MANAGE_USERS)
def invite(request: HttpRequest, branch: Branch) -> HttpResponse:
    actor = request.membership  # type: ignore[attr-defined]
    _run(
        request,
        forms.InviteForm(request.POST, prefix="invite"),
        lambda d: services.invite_consultant(actor=actor, branch=branch, **d),
        "Invitation recorded. The consultant must sign in here and accept it.",
    )
    return redirect("core:branch", branch.public_id)


@require_POST
@branch_view(Perm.MANAGE_USERS)
def grant(request: HttpRequest, branch: Branch) -> HttpResponse:
    actor = request.membership  # type: ignore[attr-defined]

    def action(data: dict[str, str]) -> None:
        # Any member of this lab, so staff can be added to another branch.
        target = selectors.lab_member_by_username(data["username"])
        if target is None:
            raise ValidationError("No such member in this laboratory.")
        services.assign_role(actor=actor, target=target, branch=branch, role=data["role"])

    _run(
        request,
        forms.GrantRoleForm(request.POST, prefix="grant"),
        action,
        "Role granted.",
    )
    return redirect("core:branch", branch.public_id)


@require_POST
@branch_view(Perm.MANAGE_USERS)
def member_action(
    request: HttpRequest, branch: Branch, member_id: UUID, action: str
) -> HttpResponse:
    actor = request.membership  # type: ignore[attr-defined]
    target = get_object_or_404(selectors.branch_members(branch), public_id=member_id)
    if action == "end":
        _run(
            request,
            forms.EndForm(request.POST),
            lambda d: services.end_membership(actor=actor, target=target, **d),
            "Membership ended.",
        )
    elif action == "reset":
        _run(
            request,
            forms.ResetPasswordForm(request.POST),
            lambda d: services.reset_password(actor=actor, target=target, **d),
            "Temporary password set.",
        )
    elif action == "revoke":
        role = request.POST.get("role", "")
        services.revoke_role(actor=actor, target=target, branch=branch, role=role)
        messages.success(request, "Role removed.")
    else:
        raise Http404
    return redirect("core:branch", branch.public_id)
