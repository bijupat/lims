"""Branch read queries, always scoped to what the membership may see."""

from django.db.models import QuerySet

from apps.accounts.models import Membership
from apps.core.models import Branch


def branches_for(membership: Membership) -> QuerySet[Branch]:
    """Active branches in which the member holds at least one role."""
    return Branch.objects.filter(
        is_active=True,
        pk__in=membership.role_assignments.values("branch_id"),
    ).only("id", "public_id", "code", "name", "tenant_id")
