"""Common statement review validation for direct submission and incoming sync."""

from decimal import Decimal

from rest_framework import serializers


def recorded_reviewer(provenance):
    """An incoming actor FK can point to a fallback account. Only show the recorded name."""
    name = provenance.get("reviewer") if isinstance(provenance, dict) else None
    if isinstance(name, str) and 0 < len(name) <= 150 and name.strip() and name.isprintable():
        return name
    return None


def amount_field(**kwargs):
    return serializers.DecimalField(max_digits=20, decimal_places=4, min_value=Decimal("0.0001"), **kwargs)


class Review(serializers.Serializer):
    date = serializers.DateField()
    amount = amount_field()
    currency = serializers.RegexField("^[A-Z]{3}$")
    direction = serializers.ChoiceField(["debit", "credit"])
    description = serializers.CharField(max_length=500, allow_blank=True, default="")
    column = serializers.IntegerField(min_value=0, max_value=255)
    account = serializers.CharField(max_length=120, allow_blank=True, default="")
    posting_date = serializers.DateField(allow_null=True, default=None)
    balance = serializers.DecimalField(max_digits=20, decimal_places=4, allow_null=True, default=None)
    confirmed = serializers.BooleanField(default=False)

    def to_internal_value(self, data):
        if isinstance(data, dict):
            data = {**data, **{k: None for k in ("posting_date", "balance") if data.get(k) == ""}}
        return super().to_internal_value(data)
