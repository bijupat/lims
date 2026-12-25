"""Append and verify audit events.

Call record() from services inside the transaction that makes the change.
The chain head row stays locked until that transaction commits, which
serialises writes within one branch.
"""

import hashlib
import hmac
import json
from typing import Any

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent, ChainHead
from apps.core.models import Branch
from apps.core.tenancy import current_tenant_id


def _digest(event: AuditEvent) -> str:
    payload = [
        event.tenant_id,
        event.branch_id,
        event.seq,
        event.actor_id,
        event.action,
        event.object_type,
        event.object_id,
        event.before,
        event.after,
        event.reason,
        event.request_id,
        event.created_at.timestamp(),
        event.prev_hash,
    ]
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(settings.AUDIT_HMAC_KEY.encode(), body, hashlib.sha256).hexdigest()


def record(
    *,
    actor_id: int | None,
    action: str,
    obj: models.Model | None = None,
    branch: Branch | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str = "",
) -> AuditEvent:
    """Append one event to the current tenant's chain for this branch."""
    from apps.core.middleware import request_id_var

    tenant_id = current_tenant_id()
    if tenant_id is None:
        raise RuntimeError("Audit events require a tenant context.")
    with transaction.atomic():
        ChainHead.objects.get_or_create(tenant_id=tenant_id, branch=branch)
        head = ChainHead.objects.select_for_update().get(
            tenant_id=tenant_id, branch=branch
        )
        event = AuditEvent(
            tenant_id=tenant_id,
            branch=branch,
            seq=head.last_seq + 1,
            actor_id=actor_id,
            action=action,
            object_type=obj._meta.label_lower if obj else "",
            object_id=str(getattr(obj, "public_id", obj.pk)) if obj else "",
            before=before,
            after=after,
            reason=reason,
            request_id=request_id_var.get(),
            created_at=timezone.now(),
            prev_hash=head.last_hash,
        )
        event.hash = _digest(event)
        event.save(force_insert=True)
        head.last_seq, head.last_hash = event.seq, event.hash
        head.save(update_fields=["last_seq", "last_hash"])
    return event


def verify_chains() -> list[str]:
    """Check every chain of the current tenant; return the problems found."""
    problems: list[str] = []
    seen: dict[int | None, tuple[int, str]] = {}
    events = AuditEvent.objects.order_by("branch_id", "seq").iterator(chunk_size=2000)
    for event in events:
        last_seq, last_hash = seen.get(event.branch_id, (0, ""))
        where = f"branch={event.branch_id} seq={event.seq}"
        if event.seq != last_seq + 1:
            problems.append(f"{where}: gap in sequence")
        if event.prev_hash != last_hash:
            problems.append(f"{where}: broken link")
        if not hmac.compare_digest(event.hash, _digest(event)):
            problems.append(f"{where}: content altered")
        seen[event.branch_id] = (event.seq, event.hash)
    heads = {h.branch_id: (h.last_seq, h.last_hash) for h in ChainHead.objects.all()}
    for branch_id in sorted(heads.keys() | seen.keys(), key=lambda b: b or 0):
        if heads.get(branch_id) != seen.get(branch_id):
            problems.append(f"branch={branch_id}: head does not match last event")
    return problems
