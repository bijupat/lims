"""Fixtures: two synthetic labs, and a switch to the restricted application role."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from django.conf import settings
from django.db import connection
from django.db.backends.signals import connection_created
from django.test import Client

from apps.accounts import services
from apps.accounts.models import Membership
from apps.core.models import Branch, Tenant
from apps.core.services import add_branch, create_tenant
from apps.core.tenancy import tenant_context

PASSWORD = "Synthetic-Passw0rd!"


@dataclass
class Lab:
    tenant: Tenant
    branch: Branch
    branch2: Branch
    admin: Membership


def make_lab(slug: str) -> Lab:
    tenant = create_tenant(
        slug=slug,
        name=f"{slug.title()} Synthetic Lab",
        branch_code="BR1",
        branch_name="One",
        admin_username=f"{slug}.admin",
        password=PASSWORD,
        must_change_password=False,
    )
    branch2 = add_branch(
        tenant=tenant, code="BR2", name="Two", admin_username=f"{slug}.admin"
    )
    with tenant_context(tenant.pk):
        branch = Branch.objects.get(tenant=tenant, code="BR1")
        admin = Membership.objects.get(tenant=tenant)
    return Lab(tenant, branch, branch2, admin)


def make_member(
    lab: Lab, username: str, role: str, branch: Branch | None = None
) -> Membership:
    """Create a ready-to-use member (temporary-password step already done)."""
    with tenant_context(lab.tenant.pk):
        member = services.create_lab_user(
            actor=lab.admin,
            branch=branch or lab.branch,
            username=username,
            password=PASSWORD,
            role=role,
        )
        member.user.must_change_password = False
        member.user.save(update_fields=["must_change_password"])
    return member


def sign_in(lab: Lab, username: str) -> Client:
    client = Client(HTTP_HOST=f"{lab.tenant.slug}.localhost")
    response = client.post(
        "/accounts/login/", {"username": username, "password": PASSWORD}
    )
    assert response.status_code == 302, "sign-in failed"
    return client


def _set_role(sender: Any, connection: Any, **kwargs: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f'SET ROLE "{settings.DB_APP_ROLE}"')


@pytest.fixture
def use_app_role() -> Iterator[Any]:
    """Call the returned function after owner-level setup is finished."""

    def switch() -> None:
        connection.ensure_connection()
        _set_role(None, connection)
        connection_created.connect(_set_role)

    yield switch
    connection_created.disconnect(_set_role)
    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")


@pytest.fixture
def labs(db: None, use_app_role: Any) -> tuple[Lab, Lab]:
    pair = make_lab("alpha"), make_lab("beta")
    use_app_role()
    return pair
