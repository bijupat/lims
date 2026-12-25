"""AT-22 to AT-25: tenant isolation enforced by PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from django.apps import apps
from django.conf import settings
from django.db import DatabaseError, IntegrityError, connection, transaction

from apps.accounts.models import Membership, Role, RoleAssignment
from apps.core.models import Branch, Tenant, TenantOwned
from apps.core.tenancy import current_tenant_id, tenant_context
from tests.conftest import Lab, make_lab, sign_in


def test_tests_really_run_as_the_restricted_role(labs: tuple[Lab, Lab]) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
            "WHERE rolname = current_user"
        )
        assert cursor.fetchone() == (settings.DB_APP_ROLE, False, False)


def test_every_tenant_table_has_forced_rls_and_grants(db: None) -> None:
    tables = [m._meta.db_table for m in apps.get_models() if issubclass(m, TenantOwned)]
    assert len(tables) == 5
    with connection.cursor() as cursor:
        for table in tables:
            cursor.execute(
                "SELECT c.relrowsecurity, c.relforcerowsecurity, "
                "(SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid), "
                "has_table_privilege(%s, c.oid, 'SELECT') "
                "FROM pg_class c WHERE c.oid = %s::regclass",
                [settings.DB_APP_ROLE, table],
            )
            assert cursor.fetchone() == (True, True, 1, True), table


def test_at22_unfiltered_queries_never_cross_tenants(labs: tuple[Lab, Lab]) -> None:
    alpha, beta = labs
    with tenant_context(alpha.tenant.pk):
        assert set(Branch.objects.values_list("tenant_id", flat=True)) == {
            alpha.tenant.pk
        }
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM accounts_membership WHERE tenant_id = %s",
                [beta.tenant.pk],
            )
            assert cursor.fetchone() == (0,)
        assert Branch.objects.filter(pk=beta.branch.pk).update(name="x") == 0


def test_at23_cross_tenant_link_is_refused(labs: tuple[Lab, Lab]) -> None:
    alpha, beta = labs
    with tenant_context(alpha.tenant.pk):
        with pytest.raises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            RoleAssignment.objects.create(
                tenant_id=alpha.tenant.pk,
                membership=alpha.admin,
                branch_id=beta.branch.pk,
                role=Role.RECEPTION,
            )


def test_at24_no_context_means_no_rows_and_no_writes(labs: tuple[Lab, Lab]) -> None:
    alpha, _ = labs
    assert current_tenant_id() is None
    assert not Branch.objects.exists()
    assert not Membership.objects.exists()
    with pytest.raises(DatabaseError), transaction.atomic():
        Branch.objects.create(tenant_id=alpha.tenant.pk, code="X", name="X")


def test_app_role_cannot_create_tenants(labs: tuple[Lab, Lab]) -> None:
    with pytest.raises(DatabaseError), transaction.atomic():
        Tenant.objects.create(slug="intruder", name="Intruder")


@pytest.mark.django_db(transaction=True)
def test_at25_nothing_carries_over_on_a_reused_thread(use_app_role: Any) -> None:
    alpha = make_lab("alpha")
    use_app_role()

    def scoped() -> int:
        with tenant_context(alpha.tenant.pk):
            return Branch.objects.count()

    def unscoped() -> tuple[int, int | None]:
        return Branch.objects.count(), current_tenant_id()

    def close() -> None:
        connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:  # one thread, one connection
        assert pool.submit(scoped).result() == 2
        assert pool.submit(unscoped).result() == (0, None)
        pool.submit(close).result()

    sign_in(alpha, "alpha.admin").get("/")
    assert current_tenant_id() is None


def test_unknown_subdomain_is_404(labs: tuple[Lab, Lab], client: Any) -> None:
    assert client.get("/", HTTP_HOST="gamma.localhost").status_code == 404
