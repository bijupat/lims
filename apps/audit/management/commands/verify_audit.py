"""Verify audit chains and print chain heads for off-server storage."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.audit.models import ChainHead
from apps.audit.services import verify_chains
from apps.core.models import Tenant
from apps.core.tenancy import tenant_context


class Command(BaseCommand):
    help = "Verify every tenant's audit hash chain."

    def handle(self, *args: Any, **options: Any) -> None:
        failed = False
        for tenant in Tenant.objects.order_by("slug"):
            with tenant_context(tenant.pk):
                problems = verify_chains()
                for head in ChainHead.objects.order_by("branch_id"):
                    self.stdout.write(
                        f"{tenant.slug} branch={head.branch_id} "
                        f"seq={head.last_seq} hash={head.last_hash}"
                    )
            for problem in problems:
                self.stderr.write(f"{tenant.slug}: {problem}")
            failed = failed or bool(problems)
        if failed:
            raise CommandError("Audit verification failed.")
        self.stdout.write(self.style.SUCCESS("All audit chains verified."))
