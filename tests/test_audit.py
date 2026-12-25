"""AT-03, AT-04, atomicity and concurrent appends."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction

from apps.audit.models import AuditEvent
from apps.audit.services import record, verify_chains
from apps.core.tenancy import tenant_context
from tests.conftest import Lab, make_lab


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_auditevent SET reason = 'x'",
        "DELETE FROM audit_auditevent",
        "TRUNCATE audit_auditevent",
    ],
)
def test_at03_app_role_cannot_change_audit_rows(labs: tuple[Lab, Lab], sql: str) -> None:
    alpha, _ = labs
    with tenant_context(alpha.tenant.pk):
        with pytest.raises(DatabaseError, match="permission denied"):
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql)


def test_at04_owner_edit_is_detected_at_that_row(db: None) -> None:
    alpha = make_lab("alpha")  # stays on the owner role
    with tenant_context(alpha.tenant.pk):
        for n in range(3):
            record(actor_id=None, action="test.event", after={"n": n})
        assert verify_chains() == []
        AuditEvent.objects.filter(branch=None, seq=3).update(reason="tampered")
        assert verify_chains() == ["branch=None seq=3: content altered"]


def test_at04_removing_the_last_row_is_detected(db: None) -> None:
    alpha = make_lab("alpha")
    with tenant_context(alpha.tenant.pk):
        record(actor_id=None, action="test.event")
        AuditEvent.objects.filter(action="test.event").delete()
        assert verify_chains() == ["branch=None: head does not match last event"]


def test_audit_row_rolls_back_with_its_change(labs: tuple[Lab, Lab]) -> None:
    alpha, _ = labs
    with tenant_context(alpha.tenant.pk):
        before = AuditEvent.objects.count()
        with pytest.raises(RuntimeError), transaction.atomic():
            record(actor_id=None, action="test.event")
            raise RuntimeError("the change failed")
        assert AuditEvent.objects.count() == before
        assert verify_chains() == []


@pytest.mark.django_db(transaction=True)
def test_concurrent_appends_keep_one_unbroken_chain(use_app_role: Any) -> None:
    alpha = make_lab("alpha")
    use_app_role()

    def append(n: int) -> None:
        try:
            with tenant_context(alpha.tenant.pk):
                record(actor_id=None, action="test.concurrent", after={"n": n})
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(append, range(50)))  # includes the race to create the head

    with tenant_context(alpha.tenant.pk):
        seqs = list(
            AuditEvent.objects.filter(branch=None)
            .order_by("seq")
            .values_list("seq", flat=True)
        )
        assert seqs == list(range(1, len(seqs) + 1))
        assert AuditEvent.objects.filter(action="test.concurrent").count() == 50
        assert verify_chains() == []
