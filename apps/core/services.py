"""Platform-level mutations (owner database role only)."""

from django.db import transaction

from apps.accounts.models import Membership, MembershipStatus, Role, RoleAssignment, User
from apps.audit.services import record
from apps.core.models import Branch, Tenant
from apps.core.tenancy import tenant_context


def add_branch(*, tenant: Tenant, code: str, name: str, admin_username: str) -> Branch:
    """Add a branch and make an existing member of the lab its branch admin."""
    with tenant_context(tenant.pk):
        membership = Membership.objects.get(
            user__username=admin_username.lower(), status=MembershipStatus.ACTIVE
        )
        branch = Branch(tenant=tenant, code=code, name=name)
        branch.full_clean()
        branch.save()
        RoleAssignment.objects.create(
            tenant=tenant, membership=membership, branch=branch, role=Role.BRANCH_ADMIN
        )
        record(actor_id=None, action="branch.created", obj=branch, branch=branch)
    return branch


def create_tenant(
    *,
    slug: str,
    name: str,
    branch_code: str,
    branch_name: str,
    admin_username: str,
    password: str,
    must_change_password: bool = True,
) -> Tenant:
    """Create a lab with one branch and its first branch admin."""
    with transaction.atomic():
        tenant = Tenant(slug=slug, name=name)
        tenant.full_clean()
        tenant.save()
        with tenant_context(tenant.pk):
            branch = Branch.objects.create(
                tenant=tenant, code=branch_code, name=branch_name
            )
            user = User(
                username=admin_username.lower(),
                must_change_password=must_change_password,
            )
            user.set_password(password)
            user.save()
            membership = Membership.objects.create(
                tenant=tenant, user=user, status=MembershipStatus.ACTIVE
            )
            RoleAssignment.objects.create(
                tenant=tenant,
                membership=membership,
                branch=branch,
                role=Role.BRANCH_ADMIN,
            )
            record(
                actor_id=None, action="tenant.created", obj=branch, after={"slug": slug}
            )
    return tenant
