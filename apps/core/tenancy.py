"""Sets the PostgreSQL tenant context that row-level security reads."""

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection, transaction


def current_tenant_id() -> int | None:
    """Return the tenant id set on this connection, if any."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT NULLIF(current_setting('app.tenant_id', true), '')")
        row = cursor.fetchone()
    return int(row[0]) if row and row[0] else None


def _set_tenant(value: int | None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            ["" if value is None else str(value)],
        )


@contextmanager
def tenant_context(tenant_id: int) -> Iterator[None]:
    """Run a transaction scoped to one tenant.

    The setting is transaction-local. The previous value is restored on success;
    on error the (savepoint) rollback restores it. Safe in worker threads because
    Django connections are per thread.
    """
    with transaction.atomic():
        previous = current_tenant_id()
        _set_tenant(tenant_id)
        yield
        _set_tenant(previous)
