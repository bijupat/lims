"""Append-only audit events, hash chained per tenant and branch."""

from django.db import models

from apps.core.models import Branch, TenantOwned


class AuditEvent(TenantOwned):
    branch = models.ForeignKey(
        Branch, null=True, on_delete=models.PROTECT, related_name="+"
    )
    seq = models.PositiveBigIntegerField()
    actor_id = models.BigIntegerField(null=True)
    action = models.CharField(max_length=60)
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.CharField(max_length=40, blank=True)
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)
    reason = models.TextField(blank=True)
    request_id = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField()
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "seq"],
                name="audit_chain_seq_uniq",
                nulls_distinct=False,
            )
        ]

    def __str__(self) -> str:
        return f"{self.action} #{self.seq}"


class ChainHead(TenantOwned):
    """Latest link of one chain; locked while appending."""

    branch = models.ForeignKey(
        Branch, null=True, on_delete=models.PROTECT, related_name="+"
    )
    last_seq = models.PositiveBigIntegerField(default=0)
    last_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch"],
                name="audit_head_uniq",
                nulls_distinct=False,
            )
        ]

    def __str__(self) -> str:
        return f"head {self.tenant_id}/{self.branch_id} @ {self.last_seq}"
