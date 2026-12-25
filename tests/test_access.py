"""AT-01, AT-02, AT-26 and the account-takeover rules."""

from typing import Any

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext

from apps.accounts import services
from apps.accounts.models import Membership, MembershipStatus, Role, User
from apps.audit.models import AuditEvent
from apps.core.tenancy import tenant_context
from tests.conftest import PASSWORD, Lab, make_member, sign_in


def test_at01_other_branch_and_other_lab_are_404(labs: tuple[Lab, Lab]) -> None:
    alpha, beta = labs
    make_member(alpha, "rec", Role.RECEPTION)
    client = sign_in(alpha, "rec")
    assert client.get(f"/branches/{alpha.branch.public_id}/").status_code == 200
    for branch in (alpha.branch2, beta.branch):
        response = client.get(f"/branches/{branch.public_id}/")
        assert response.status_code == 404
        assert branch.name.encode() not in response.content


def test_at02_forbidden_post_is_403_unchanged_and_logged(
    labs: tuple[Lab, Lab],
) -> None:
    """No authorise URL exists until Phase 4, so this uses role granting."""
    alpha, _ = labs
    target = make_member(alpha, "rec", Role.RECEPTION)
    client = sign_in(alpha, "rec")
    response = client.post(
        f"/branches/{alpha.branch.public_id}/roles/",
        {"grant-username": "rec", "grant-role": Role.AUTHORISER},
    )
    assert response.status_code == 403
    with tenant_context(alpha.tenant.pk):
        assert list(target.role_assignments.values_list("role", flat=True)) == [
            Role.RECEPTION
        ]
        assert AuditEvent.objects.filter(action="access.denied").count() == 1


def test_session_cookie_is_useless_on_another_subdomain(
    labs: tuple[Lab, Lab],
) -> None:
    alpha, _ = labs
    client = sign_in(alpha, "alpha.admin")
    response = client.get("/", HTTP_HOST="beta.localhost")
    assert response.status_code == 302 and "/accounts/login/" in response["Location"]


def test_non_member_sign_in_looks_like_a_wrong_password(
    labs: tuple[Lab, Lab],
) -> None:
    client = Client(HTTP_HOST="beta.localhost")

    def errors(username: str, password: str) -> Any:
        data = {"username": username, "password": password}
        return client.post("/accounts/login/", data).context["form"].non_field_errors()

    assert errors("alpha.admin", PASSWORD) == errors("alpha.admin", "wrong")


def test_admin_cannot_grant_themselves_a_role(labs: tuple[Lab, Lab]) -> None:
    alpha, _ = labs
    with tenant_context(alpha.tenant.pk), pytest.raises(PermissionDenied):
        services.assign_role(
            actor=alpha.admin,
            target=alpha.admin,
            branch=alpha.branch,
            role=Role.AUTHORISER,
        )


def test_branch_admin_cannot_end_access_reaching_another_branch(
    labs: tuple[Lab, Lab],
) -> None:
    alpha, _ = labs
    one_branch_admin = make_member(alpha, "br1.admin", Role.BRANCH_ADMIN)
    target = make_member(alpha, "tech", Role.TECHNICIAN)
    with tenant_context(alpha.tenant.pk):
        services.assign_role(
            actor=alpha.admin, target=target, branch=alpha.branch2, role=Role.TECHNICIAN
        )
        with pytest.raises(PermissionDenied):
            services.end_membership(actor=one_branch_admin, target=target, reason="x")


def invite(lab: Lab, username: str, hpr: str, evidence: str) -> Membership:
    with tenant_context(lab.tenant.pk):
        return services.invite_consultant(
            actor=lab.admin,
            branch=lab.branch,
            username=username,
            hpr_id=hpr,
            evidence=evidence,
            role=Role.AUTHORISER,
        )


def test_at26_second_lab_needs_hpr_evidence(labs: tuple[Lab, Lab]) -> None:
    alpha, beta = labs
    make_member(alpha, "dr.a", Role.AUTHORISER)
    for hpr, evidence in (("", "seen"), ("HPR-SYN-1", "")):
        with pytest.raises(ValidationError):
            invite(beta, "dr.a", hpr, evidence)
    with tenant_context(beta.tenant.pk), pytest.raises(ValidationError) as caught:
        services.create_lab_user(
            actor=beta.admin,
            branch=beta.branch,
            username="dr.a",
            password=PASSWORD,
            role=Role.AUTHORISER,
        )
    assert "alpha" not in str(caught.value).lower()


def test_at26_database_refuses_a_second_primary_lab(labs: tuple[Lab, Lab]) -> None:
    alpha, beta = labs
    member = make_member(alpha, "tech", Role.TECHNICIAN)
    with tenant_context(beta.tenant.pk):
        with pytest.raises(IntegrityError), transaction.atomic():
            Membership.objects.create(
                tenant_id=beta.tenant.pk,
                user_id=member.user_id,
                status=MembershipStatus.ACTIVE,
            )
        with pytest.raises(IntegrityError), transaction.atomic():
            Membership.objects.create(
                tenant_id=beta.tenant.pk,
                user_id=member.user_id,
                status=MembershipStatus.ACTIVE,
                is_additional=True,
            )


def test_consultant_flow_and_credential_protection(labs: tuple[Lab, Lab]) -> None:
    alpha, beta = labs
    home = make_member(alpha, "dr.a", Role.AUTHORISER)
    invitation = invite(beta, "dr.a", "HPR-SYN-1", "Synthetic check")

    client = sign_in(beta, "dr.a")
    assert client.get("/")["Location"] == "/accounts/invitation/"
    assert client.get(f"/branches/{beta.branch.public_id}/").status_code == 404
    assert client.post("/accounts/invitation/")["Location"] == "/"
    assert client.get(f"/branches/{beta.branch.public_id}/").status_code == 200
    assert client.get(f"/branches/{alpha.branch.public_id}/").status_code == 404

    for lab, target in ((alpha, home), (beta, invitation)):
        with tenant_context(lab.tenant.pk), pytest.raises(PermissionDenied):
            services.reset_password(
                actor=lab.admin, target=target, password="Another-Passw0rd!"
            )

    with tenant_context(beta.tenant.pk):
        services.end_membership(actor=beta.admin, target=invitation, reason="Ended")
    assert client.get(f"/branches/{beta.branch.public_id}/").status_code == 404
    sign_in(alpha, "dr.a")


def test_temporary_password_must_be_changed_before_accepting(
    labs: tuple[Lab, Lab],
) -> None:
    alpha, beta = labs
    with tenant_context(alpha.tenant.pk):
        services.create_lab_user(
            actor=alpha.admin,
            branch=alpha.branch,
            username="dr.b",
            password=PASSWORD,
            role=Role.AUTHORISER,
        )
    invitation = invite(beta, "dr.b", "HPR-SYN-2", "Synthetic check")
    user = User.objects.get(username="dr.b")
    with tenant_context(beta.tenant.pk), pytest.raises(ValidationError):
        services.accept_invitation(user=user, membership=invitation)
    assert sign_in(alpha, "dr.b").get("/")["Location"] == "/accounts/password/"


def test_admin_screens_work_over_http(labs: tuple[Lab, Lab]) -> None:
    alpha, _ = labs
    client = sign_in(alpha, "alpha.admin")
    base = f"/branches/{alpha.branch.public_id}"
    client.post(
        f"{base}/users/",
        {"new-username": "Phleb", "new-password": PASSWORD, "new-role": "phlebotomist"},
    )
    client.post(f"{base}/roles/", {"grant-username": "phleb", "grant-role": "billing"})
    with tenant_context(alpha.tenant.pk):
        member = Membership.objects.get(user__username="phleb")
        assert member.role_assignments.count() == 2
    client.post(f"{base}/members/{member.public_id}/revoke/", {"role": "billing"})
    client.post(f"{base}/members/{member.public_id}/reset/", {"password": PASSWORD})
    client.post(f"{base}/members/{member.public_id}/end/", {"reason": "Left"})
    with tenant_context(alpha.tenant.pk):
        member.refresh_from_db()
        assert member.status == MembershipStatus.ENDED
        actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {
        "membership.created",
        "role.granted",
        "role.revoked",
        "password.reset",
        "membership.ended",
    } <= actions


def test_staff_page_query_count_does_not_grow(labs: tuple[Lab, Lab]) -> None:
    alpha, _ = labs
    client = sign_in(alpha, "alpha.admin")
    url = f"/branches/{alpha.branch.public_id}/"

    def queries() -> int:
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(url).status_code == 200
        return len(ctx)

    make_member(alpha, "u0", Role.RECEPTION)
    few = queries()
    for i in range(1, 15):
        make_member(alpha, f"u{i}", Role.RECEPTION)
    assert queries() == few
    print(f"staff page queries: {few}")


def test_existing_member_can_be_added_to_another_branch(
    labs: tuple[Lab, Lab],
) -> None:
    alpha, _ = labs
    member = make_member(alpha, "tech", Role.TECHNICIAN)
    client = sign_in(alpha, "alpha.admin")
    client.post(
        f"/branches/{alpha.branch2.public_id}/roles/",
        {"grant-username": "tech", "grant-role": "technician"},
    )
    with tenant_context(alpha.tenant.pk):
        assert member.role_assignments.count() == 2


def test_member_without_roles_is_still_protected(labs: tuple[Lab, Lab]) -> None:
    alpha, _ = labs
    staff = make_member(alpha, "rec", Role.RECEPTION)
    target = make_member(alpha, "tech", Role.TECHNICIAN)
    with tenant_context(alpha.tenant.pk):
        services.revoke_role(
            actor=alpha.admin, target=target, branch=alpha.branch, role=Role.TECHNICIAN
        )
        with pytest.raises(PermissionDenied):
            services.end_membership(actor=staff, target=target, reason="x")
        with pytest.raises(PermissionDenied):
            services.reset_password(actor=staff, target=target, password=PASSWORD)
        services.end_membership(actor=alpha.admin, target=target, reason="Left")
