"""Membership read queries. RLS restricts every one of them to the current lab."""

from django.db.models import Prefetch, QuerySet

from apps.accounts.models import Membership, MembershipStatus, RoleAssignment
from apps.core.models import Branch


def get_active_membership(user_id: int) -> Membership | None:
    return Membership.objects.filter(
        user_id=user_id, status=MembershipStatus.ACTIVE
    ).first()


def get_invitation(user_id: int) -> Membership | None:
    return Membership.objects.filter(
        user_id=user_id, status=MembershipStatus.INVITED
    ).first()


def lab_member_by_username(username: str) -> Membership | None:
    """An open membership of the current lab, in any branch."""
    return (
        Membership.objects.filter(user__username=username.strip().lower())
        .exclude(status=MembershipStatus.ENDED)
        .first()
    )


def branch_members(branch: Branch) -> QuerySet[Membership]:
    """Members holding a role in the branch: 2 queries for any number of members."""
    roles = RoleAssignment.objects.filter(branch=branch).only(
        "id", "membership_id", "role"
    )
    return (
        Membership.objects.filter(
            pk__in=RoleAssignment.objects.filter(branch=branch).values("membership_id")
        )
        .exclude(status=MembershipStatus.ENDED)
        .select_related("user")
        .prefetch_related(
            Prefetch("role_assignments", queryset=roles, to_attr="branch_roles")
        )
        .order_by("user__username", "id")
    )
