"""Confirmed, installation-local reconciliation. Source decisions themselves stay immutable."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class ReviewedInvoice(models.Model):
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE)
    anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT)
    reference = models.CharField(max_length=80)
    date = models.DateField()
    amount = models.DecimalField(max_digits=20, decimal_places=4)
    currency = models.CharField(max_length=3)
    direction = models.CharField(max_length=6, choices=[("debit", "Payable"), ("credit", "Receivable")])
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "anchor"], name="recon_invoice_anchor"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="recon_invoice_amount"),
        ]


class PaymentAllocation(models.Model):
    invoice = models.ForeignKey(ReviewedInvoice, on_delete=models.CASCADE, related_name="allocations")
    payment = models.ForeignKey("analysis.TransactionDecision", on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=20, decimal_places=4)
    refund_of = models.ForeignKey("self", null=True, on_delete=models.CASCADE, related_name="refunds")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True)
    undone_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="recon_allocation_amount"),
            models.UniqueConstraint(fields=["invoice", "payment"], condition=Q(undone_at__isnull=True),
                                    name="recon_active_invoice_payment"),
        ]
