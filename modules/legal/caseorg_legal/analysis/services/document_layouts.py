"""Validate statement layouts separately from the immutable review decisions."""

from datetime import date, timedelta
from decimal import Decimal

from rest_framework import serializers

from caseorg_core.extraction.tables import validate_pdf_options

# Headings are compared without case, underscores or a trailing unit such as "(원)" (statement_values.heading_name).
FIELDS = {
    "date": ("date", "transaction date", "trans date", "trans. date", "tran date", "날짜", "거래일자", "거래일", "거래일시",
             "거래 일시"),
    "posting_date": ("posting date", "posted", "posted date", "post date", "기장일"),
    "description": ("description", "details", "memo", "payee", "narrative", "transaction description", "description 1",
                    "description 2", "sub-description", "적요", "내용", "기재내용", "거래내용"),
    "account": ("account", "account number", "account no", "account reference", "계좌번호"),
    "amount": ("amount", "value", "transaction amount", "cad$", "usd$", "금액", "거래금액", "거래 금액"),
    "credit": ("credit", "credits", "credit amount", "deposit", "deposits", "deposit amount", "money in", "paid in",
               "receipts", "입금", "입금액", "맡기신금액"),
    "debit": ("debit", "debits", "debit amount", "withdrawal", "withdrawals", "withdrawal amount", "money out",
              "paid out", "payments", "출금", "출금액", "찾으신금액"),
    "currency": ("currency", "currency code", "ccy", "통화"),
    "balance": ("balance", "running balance", "running bal.", "잔액", "거래후잔액", "거래후 잔액", "거래 후 잔액"),
    # A column that says "debit" or "credit" (입금 / 출금) beside one amount column.
    "type": ("type", "transaction type", "type of transaction", "debit/credit", "credit/debit", "dr/cr", "cr/dr",
             "direction", "구분", "거래구분", "거래유형", "거래 유형", "입출금구분"),
}
MONEY = ("amount", "debit", "credit")


class Layout(serializers.Serializer):
    name = serializers.CharField(max_length=60, required=False)
    pdf = serializers.DictField(required=False)
    header_row = serializers.IntegerField(min_value=1, max_value=10000, required=False)
    mapping = serializers.DictField(child=serializers.IntegerField(min_value=0, max_value=255), required=False)
    date_order = serializers.ChoiceField(["iso", "dmy", "mdy", "ymd"], required=False)
    currency = serializers.RegexField(r"^[A-Z]{3}$", required=False)
    account_ref = serializers.CharField(max_length=120, required=False)
    period_start = serializers.DateField(required=False)
    period_end = serializers.DateField(required=False)
    convention = serializers.ChoiceField(["credit_increases", "debit_increases"], required=False)
    opening = serializers.DecimalField(max_digits=20, decimal_places=4, required=False)
    closing = serializers.DecimalField(max_digits=20, decimal_places=4, required=False)

    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError("Unknown statement option.")
        return super().to_internal_value(data)

    def validate_pdf(self, value):
        if set(value) - {"columns", "crop"}:
            raise serializers.ValidationError("Unknown PDF setting.")
        try:
            validate_pdf_options(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value

    def validate_mapping(self, value):
        if set(value) - set(FIELDS) or len(set(value.values())) != len(value):
            raise serializers.ValidationError("Choose a different source column for each field.")
        if "date" not in value or not set(value).intersection(MONEY):
            raise serializers.ValidationError("Map a date and at least one amount column.")
        if "amount" in value and ("credit" in value or "debit" in value):
            raise serializers.ValidationError("Choose one signed amount or separate debit and credit columns.")
        return value

    def validate(self, data):
        if "period_start" in data or "period_end" in data:
            if not {"period_start", "period_end", "account_ref", "currency"}.issubset(data):
                raise serializers.ValidationError("Enter both period dates, an account reference and a currency.")
            if data["period_start"] > data["period_end"]:
                raise serializers.ValidationError("The end of the statement must follow its start.")
            for key in ("period_start", "period_end"):
                data[key] = data[key].isoformat()
        if "opening" in data or "closing" in data:
            if not {"convention", "currency", "opening", "closing"}.issubset(data):
                raise serializers.ValidationError("Choose a currency, account convention and both balances.")
            for key in ("opening", "closing"):
                data[key] = str(data[key])
        return data


def template(options):
    return {k: v for k, v in options.items() if k not in {"opening", "closing", "period_start", "period_end", "account_ref"}}


def reconciliation(options, decisions, count):
    """Report an exact partial total, never call incomplete or mixed accounts balanced."""
    credit = debit = Decimal(0)
    accounts = set()
    reviewed = accepted = 0
    for d in decisions:
        reviewed += 1
        if not d.accepted:
            continue
        accepted += 1
        accounts.add(d.provenance.get("account", ""))
        if (d.currency != options["currency"] or len(accounts) > 1
                or (options.get("account_ref") and d.provenance.get("account") != options["account_ref"])):
            return {"status": "mixed accounts or currencies"}
        if d.direction == "credit":
            credit += d.amount
        else:
            debit += d.amount
    delta = credit - debit
    if options["convention"] == "debit_increases":
        delta = -delta
    residual = Decimal(options["closing"]) - (Decimal(options["opening"]) + delta)
    status = "balanced" if residual == 0 else "difference"
    if not accepted or reviewed != count:
        status = "incomplete"
    return {"status": status, "credit": str(credit), "debit": str(debit), "residual": str(residual),
            "accepted": accepted, "unreviewed": count - reviewed, "currency": options["currency"]}


def period_gaps(periods):
    """Report only gaps between explicit, inclusive statement periods on the same account."""
    through = None
    for start, end in sorted(periods):
        start, end = date.fromisoformat(start), date.fromisoformat(end)
        if through and (start - through).days > 1:
            yield {"start": (through + timedelta(days=1)).isoformat(), "end": (start - timedelta(days=1)).isoformat()}
        through = max(end, through) if through else end
