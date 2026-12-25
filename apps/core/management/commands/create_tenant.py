"""Platform operator command: create a lab, its first branch and branch admin.

Run with the owner database role. The application role cannot write tenants.
"""

import getpass
from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.core.services import create_tenant


class Command(BaseCommand):
    help = "Create a laboratory tenant."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("slug")
        parser.add_argument("name")
        parser.add_argument("--branch-code", default="BR1")
        parser.add_argument("--branch-name", default="Main branch")
        parser.add_argument("--admin", required=True)

    def handle(self, *args: Any, **o: Any) -> None:
        password = getpass.getpass("Temporary password for the admin: ")
        validate_password(password)
        try:
            with transaction.atomic():
                create_tenant(
                    slug=o["slug"],
                    name=o["name"],
                    branch_code=o["branch_code"],
                    branch_name=o["branch_name"],
                    admin_username=o["admin"],
                    password=password,
                )
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Created {o['slug']}."))
