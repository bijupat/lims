"""Create two synthetic labs for local development."""

import os
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Tenant
from apps.core.services import create_tenant


class Command(BaseCommand):
    help = "Seed synthetic demo labs (DEBUG only)."

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DJANGO_DEBUG=1.")
        password = os.environ.get("SEED_PASSWORD", "")
        if len(password) < 12:
            raise CommandError("Set SEED_PASSWORD (12+ characters).")
        for slug, name in (("alpha", "Alpha Demo Lab"), ("beta", "Beta Demo Lab")):
            if Tenant.objects.filter(slug=slug).exists():
                self.stdout.write(f"{slug} exists, skipped")
                continue
            create_tenant(
                slug=slug,
                name=name,
                branch_code="BR1",
                branch_name="Demo main branch",
                admin_username=f"{slug}.admin",
                password=password,
                must_change_password=False,
            )
            self.stdout.write(f"created {slug} (user {slug}.admin)")
