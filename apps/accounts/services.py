"""Account and membership mutations. Each one authorises, writes and audits."""

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import (
    Membership,
    MembershipStatus,
    Role,
    RoleAssignment,
    User,
)
from apps.accounts.permissions import Perm, can
from apps.audit.services import record
from apps.core.models import Branch

# One message for unknown user, wrong HPR id and conflicts: nothing is disclosed.
REFUSED = "This account cannot be added. Check the details with the person."


def _require_manage(actor: Membership, branch: Branch) -> None:
    if not can(actor, Perm.MANAGE_USERS, branch):
        raise PermissionDenied


def _require_manage_all(actor: Membership, target: Membership) -> None:
    """Lab-wide actions need admin rights in every branch the target works in."""
    admin_anywhere = actor.status == MembershipStatus.ACTIVE and (
        actor.role_assignments.filter(role=Role.BRANCH_ADMIN).exists()
    )
    if not admin_anywhere or actor.tenant_id != target.tenant_id:
        raise PermissionDenied
    branch_ids = target.role_assignments.values("branch_id")
    for branch in Branch.objects.filter(pk__in=branch_ids):
        _require_manage(actor, branch)


def assign_role(
    *, actor: Membership, target: Membership, branch: Branch, role: str
) -> RoleAssignment:
    """Grant a role in one branch. Nobody may grant themselves a role."""
    _require_manage(actor, branch)
    if actor.pk == target.pk:
        raise PermissionDenied
    if role not in Role.values:
        raise ValidationError("Unknown role.")
    with transaction.atomic():
        locked = Membership.objects.select_for_update().get(pk=target.pk)
        if locked.status == MembershipStatus.ENDED:
            raise ValidationError("This membership has ended.")
        assignment, created = RoleAssignment.objects.get_or_create(
            membership=locked,
            branch=branch,
            role=role,
            defaults={"tenant_id": branch.tenant_id},
        )
        if created:
            record(
                actor_id=actor.user_id,
                action="role.granted",
                obj=locked,
                branch=branch,
                after={"role": role},
            )
    return assignment


def revoke_role(
    *, actor: Membership, target: Membership, branch: Branch, role: str
) -> None:
    """Remove one role in one branch. Nobody may change their own roles."""
    _require_manage(actor, branch)
    if actor.pk == target.pk:
        raise PermissionDenied
    with transaction.atomic():
        locked = Membership.objects.select_for_update().get(pk=target.pk)
        deleted, _ = RoleAssignment.objects.filter(
            membership=locked, branch=branch, role=role
        ).delete()
        if deleted:
            record(
                actor_id=actor.user_id,
                action="role.revoked",
                obj=locked,
                branch=branch,
                before={"role": role},
            )


def create_lab_user(
    *, actor: Membership, branch: Branch, username: str, password: str, role: str
) -> Membership:
    """Create a new account that belongs to this lab."""
    _require_manage(actor, branch)
    user = User(username=username.strip().lower(), must_change_password=True)
    validate_password(password, user)
    user.set_password(password)
    try:
        with transaction.atomic():
            user.full_clean(exclude=["password"])
            user.save()
            membership = Membership.objects.create(
                tenant_id=branch.tenant_id, user=user, status=MembershipStatus.ACTIVE
            )
            record(
                actor_id=actor.user_id,
                action="membership.created",
                obj=membership,
                branch=branch,
                after={"username": user.username},
            )
            assign_role(actor=actor, target=membership, branch=branch, role=role)
    except IntegrityError as exc:
        raise ValidationError(REFUSED) from exc
    return membership


def invite_consultant(
    *,
    actor: Membership,
    branch: Branch,
    username: str,
    hpr_id: str,
    evidence: str,
    role: str,
) -> Membership:
    """Invite an existing account from elsewhere, identified by HPR id.

    HPR verification is MANUAL: the admin records what they checked. No ABDM API
    is called. The invitation grants nothing until the user accepts it.
    """
    _require_manage(actor, branch)
    hpr_id, evidence = hpr_id.strip(), evidence.strip()
    if not (hpr_id and evidence):
        raise ValidationError("HPR ID and verification evidence are required.")
    user = User.objects.filter(username=username.strip().lower(), is_active=True).first()
    if user is None or (user.hpr_id and user.hpr_id != hpr_id):
        raise ValidationError(REFUSED)
    try:
        with transaction.atomic():
            membership = Membership.objects.create(
                tenant_id=branch.tenant_id,
                user=user,
                status=MembershipStatus.INVITED,
                is_additional=True,
                hpr_id=hpr_id,
                hpr_evidence=evidence,
                approved_by_id=actor.user_id,
            )
            record(
                actor_id=actor.user_id,
                action="membership.invited",
                obj=membership,
                branch=branch,
                after={"hpr_id": hpr_id, "verification": "manual"},
                reason=evidence,
            )
            assign_role(actor=actor, target=membership, branch=branch, role=role)
    except IntegrityError as exc:
        raise ValidationError(REFUSED) from exc
    return membership


def accept_invitation(*, user: User, membership: Membership) -> None:
    """The invited person accepts; only they can do this."""
    with transaction.atomic():
        locked = Membership.objects.select_for_update().get(pk=membership.pk)
        if locked.user_id != user.pk:
            raise PermissionDenied
        if locked.status != MembershipStatus.INVITED:
            raise ValidationError("This invitation is no longer open.")
        account = User.objects.select_for_update().get(pk=user.pk)
        if account.must_change_password:
            # Otherwise whoever set the temporary password could enter both labs.
            raise ValidationError("Change your temporary password first.")
        if account.hpr_id and account.hpr_id != locked.hpr_id:
            raise ValidationError(REFUSED)
        try:
            with transaction.atomic():
                account.hpr_id = locked.hpr_id
                account.multi_lab = True
                account.save(update_fields=["hpr_id", "multi_lab"])
                locked.status = MembershipStatus.ACTIVE
                locked.accepted_at = timezone.now()
                locked.save(update_fields=["status", "accepted_at"])
        except IntegrityError as exc:
            raise ValidationError(REFUSED) from exc
        record(actor_id=user.pk, action="membership.accepted", obj=locked)


def end_membership(*, actor: Membership, target: Membership, reason: str) -> None:
    """End access to this lab only. Other labs are unaffected."""
    if actor.pk == target.pk:
        raise PermissionDenied
    if not reason.strip():
        raise ValidationError("A reason is required.")
    with transaction.atomic():
        locked = Membership.objects.select_for_update().get(pk=target.pk)
        _require_manage_all(actor, locked)
        if locked.status == MembershipStatus.ENDED:
            return
        before = {"status": locked.status}
        locked.status = MembershipStatus.ENDED
        locked.save(update_fields=["status"])
        record(
            actor_id=actor.user_id,
            action="membership.ended",
            obj=locked,
            before=before,
            after={"status": locked.status},
            reason=reason.strip(),
        )


def reset_password(*, actor: Membership, target: Membership, password: str) -> None:
    """Set a temporary password for an account that belongs only to this lab."""
    with transaction.atomic():
        locked = Membership.objects.select_for_update().get(pk=target.pk)
        _require_manage_all(actor, locked)
        user = User.objects.select_for_update().get(pk=locked.user_id)
        if locked.status != MembershipStatus.ACTIVE or locked.is_additional:
            raise PermissionDenied
        if user.multi_lab or actor.pk == locked.pk:
            raise PermissionDenied
        validate_password(password, user)
        user.set_password(password)
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        record(actor_id=actor.user_id, action="password.reset", obj=locked)
