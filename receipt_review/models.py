"""Typed receipt fields and review rules shared by extraction and the API."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExtractedReceipt(BaseModel):
    """A prediction can be incomplete; missing values are sent for human review."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    merchant_name: str | None = Field(
        default=None,
        max_length=200,
        description="Merchant name printed on the receipt.",
    )
    transaction_date: date | None = Field(
        default=None, description="Unambiguous transaction date in YYYY-MM-DD format."
    )
    currency: str | None = Field(
        default=None,
        description="Explicit three-letter currency code; null when the symbol is ambiguous.",
    )
    total_amount: str | None = Field(
        default=None,
        description=(
            "Final amount due as a plain nonnegative decimal string, not cash tendered or change."
        ),
    )

    @field_validator("merchant_name", mode="before")
    @classmethod
    def normalize_merchant(cls, value: object) -> object:
        if isinstance(value, str):
            return " ".join(value.split()) or None
        return value

    @field_validator("transaction_date", mode="before")
    @classmethod
    def require_iso_date(cls, value: object) -> object:
        if value is None or isinstance(value, date):
            return value
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                return value
        raise ValueError("Use an unambiguous date in YYYY-MM-DD format.")

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Currency must be a three-letter code.")
        value = value.strip().upper()
        if not value:
            return None
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("Use a three-letter currency code, such as SGD.")
        return value

    @field_validator("total_amount", mode="before")
    @classmethod
    def normalize_amount(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Amount must be a decimal string, such as 12.50.")
        value = value.strip()
        if not value:
            return None
        if not re.fullmatch(r"\d{1,9}(?:\.\d{1,2})?", value):
            raise ValueError(
                "Use a nonnegative amount with at most two decimal places."
            )
        try:
            amount = Decimal(value)
        except InvalidOperation as error:
            raise ValueError("Amount is not a valid decimal.") from error
        if not amount.is_finite() or amount < 0:
            raise ValueError("Amount must be a finite nonnegative decimal.")
        return format(amount.quantize(Decimal("0.01")), "f")


class ReceiptCorrection(ExtractedReceipt):
    """A complete replacement of the four review fields, including explicit nulls."""

    merchant_name: str | None = Field(..., max_length=200)
    transaction_date: date | None = Field(...)
    currency: str | None = Field(...)
    total_amount: str | None = Field(...)


class ValidationWarning(BaseModel):
    code: str
    message: str
    field: str | None = None


def validate_receipt(receipt: ExtractedReceipt) -> list[ValidationWarning]:
    """Return review flags, rather than treating guesses as confident predictions."""

    labels = {
        "merchant_name": "merchant name",
        "transaction_date": "transaction date",
        "currency": "currency",
        "total_amount": "total amount",
    }
    warnings = [
        ValidationWarning(
            code="missing_field",
            field=field,
            message=f"Please check the receipt and provide the {label} before approval.",
        )
        for field, label in labels.items()
        if getattr(receipt, field) is None
    ]
    if receipt.transaction_date and receipt.transaction_date > date.today():
        warnings.append(
            ValidationWarning(
                code="future_date",
                field="transaction_date",
                message="This date is in the future. Check the receipt date before approval.",
            )
        )
    return warnings
