"""Tenants, branches and the base class for tenant-owned rows."""

import uuid

from django.core.validators import RegexValidator
from django.db import models


class Tenant(models.Model):
    """A laboratory organisation. Global table; only the platform role writes it."""

    slug = models.CharField(
        max_length=40,
        unique=True,
        validators=[RegexValidator(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$")],
    )
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name


class TenantOwned(models.Model):
    """Abstract base for rows protected by row-level security."""

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="+")

    class Meta:
        abstract = True


class Branch(TenantOwned):
    """A lab site."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="branch_code_uniq"),
            models.UniqueConstraint(
                fields=["tenant", "id"], name="branch_tenant_id_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"
