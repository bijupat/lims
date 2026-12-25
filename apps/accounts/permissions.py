"""Branch-scoped permission checks. Deny by default."""

from enum import StrEnum

from apps.accounts.models import Membership, MembershipStatus, Role
from apps.core.models import Branch


class Perm(StrEnum):
    VIEW_BRANCH = "branch.view"
    MANAGE_USERS = "users.manage"
    VIEW_AUDIT = "audit.view"


# Clinical permissions are added with the phases that introduce those actions.
ROLE_PERMISSIONS: dict[str, frozenset[Perm]] = {
    **{role.value: frozenset({Perm.VIEW_BRANCH}) for role in Role},
    Role.BRANCH_ADMIN: frozenset({Perm.VIEW_BRANCH, Perm.MANAGE_USERS}),
    Role.AUDITOR: frozenset({Perm.VIEW_BRANCH, Perm.VIEW_AUDIT}),
}


def can(membership: Membership | None, perm: Perm, branch: Branch) -> bool:
    """Return True if the membership holds perm in this branch (one query)."""
    if membership is None or membership.status != MembershipStatus.ACTIVE:
        return False
    if membership.tenant_id != branch.tenant_id:
        return False
    roles = [role for role, perms in ROLE_PERMISSIONS.items() if perm in perms]
    return membership.role_assignments.filter(branch=branch, role__in=roles).exists()
