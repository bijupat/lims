"""Platform operator command: add a branch to a lab (owner database role)."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from apps.core.models import Tenant
from apps.core.services import add_branch


class Command(BaseCommand):
    help = "Add a branch to a laboratory."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("slug")
        parser.add_argument("code")
        parser.add_argument("name")
        parser.add_argument("--admin", required=True, help="existing member username")

    def handle(self, *args: Any, **o: Any) -> None:
        add_branch(
            tenant=Tenant.objects.get(slug=o["slug"]),
            code=o["code"],
            name=o["name"],
            admin_username=o["admin"],
        )
        self.stdout.write(self.style.SUCCESS(f"Added branch {o['code']}."))
