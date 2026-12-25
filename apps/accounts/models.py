"""Global users, per-tenant memberships and branch-scoped role assignments."""

import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q

from apps.core.models import Branch, TenantOwned


class User(AbstractUser):
    """A login account. Global table: always reach it through Membership."""

    hpr_id = models.CharField(max_length=50, blank=True)
    must_change_password = models.BooleanField(default=False)
    # Set once the user joins a second lab; lab admins then cannot reset credentials.
    multi_lab = models.BooleanField(default=False)

    class Meta(AbstractUser.Meta):  # type: ignore[name-defined]
        constraints = [
            models.UniqueConstraint(
                fields=["hpr_id"], condition=~Q(hpr_id=""), name="user_hpr_id_uniq"
            )
        ]


class Role(models.TextChoices):
    RECEPTION = "reception", "Reception"
    PHLEBOTOMIST = "phlebotomist", "Phlebotomist"
    TECHNICIAN = "technician", "Technician"
    VERIFIER = "verifier", "Verifier"
    AUTHORISER = "authoriser", "Authoriser (pathologist)"
    BILLING = "billing", "Billing"
    QUALITY = "quality", "Quality manager"
    INTEGRATION = "integration", "Integration operator"
    BRANCH_ADMIN = "branch_admin", "Branch admin"
    AUDITOR = "auditor", "Auditor"


class MembershipStatus(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    ENDED = "ended", "Ended"


class Membership(TenantOwned):
    """A user's belonging to one lab.

    A user has one primary active membership across all labs. An additional one is
    allowed only for an HPR-identified professional, with evidence, approval and
    the user's own acceptance.
    """

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(max_length=10, choices=MembershipStatus)
    is_additional = models.BooleanField(default=False)
    hpr_id = models.CharField(max_length=50, blank=True)
    hpr_evidence = models.CharField(max_length=500, blank=True)
    approved_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "id"], name="membership_tenant_id_uniq"
            ),
            models.UniqueConstraint(
                fields=["tenant", "user"],
                condition=~Q(status="ended"),
                name="membership_one_open_per_lab",
            ),
            # Unique indexes are checked across tenants even under RLS.
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status="active", is_additional=False),
                name="membership_one_primary_lab",
            ),
            models.CheckConstraint(
                condition=Q(is_additional=False)
                | (~Q(hpr_id="") & ~Q(hpr_evidence="") & Q(approved_by__isnull=False)),
                name="membership_additional_evidence",
            ),
            models.CheckConstraint(
                condition=Q(is_additional=False)
                | ~Q(status="active")
                | Q(accepted_at__isnull=False),
                name="membership_additional_accepted",
            ),
        ]

    def __str__(self) -> str:
        return f"membership {self.public_id}"


class RoleAssignment(TenantOwned):
    """A role held by a member in one branch."""

    membership = models.ForeignKey(
        Membership, on_delete=models.CASCADE, related_name="role_assignments"
    )
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    role = models.CharField(max_length=20, choices=Role)

    class Meta:
        ordering = ["role", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "branch", "role"], name="role_assignment_uniq"
            )
        ]

    def __str__(self) -> str:
        return f"{self.role} @ branch {self.branch_id}"
