"""Receipt parsing rules for the public OCR reader."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from receipt_review.models import ExtractedReceipt

RULES_VERSION = "ocr-rules-v4"
RECOGNITION_VERSION = "photo-v2"
DateOrder = Literal["unambiguous", "dayfirst", "monthfirst"]
DATE_ORDERS = {"unambiguous", "dayfirst", "monthfirst"}

_YEAR_FIRST = re.compile(r"(?<!\w)(\d{4})\s*[-/]\s*(\d{1,2})\s*[-/]\s*(\d{1,2})(?!\w)")
_YEAR_LAST = re.compile(
    r"(?<!\w)([0-9Oo]{1,2})\s*[./-]\s*([0-9Oo]{1,2})\s*[./-]\s*(\d{4}|\d{2})(?!\w)"
)
_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_MONTH_NAME = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
_DAY_MONTH_NAME = re.compile(
    rf"(?<!\w)(\d{{1,2}})(?:st|nd|rd|th)?[\s./-]+({_MONTH_NAME})"
    r"[\s,./-]+(\d{4}|\d{2})(?!\w)",
    re.IGNORECASE,
)
_MONTH_NAME_DAY = re.compile(
    rf"(?<!\w)({_MONTH_NAME})[\s./-]+(\d{{1,2}})(?:st|nd|rd|th)?"
    r"[\s,./-]+(\d{4}|\d{2})(?!\w)",
    re.IGNORECASE,
)
_OTHER_DATE = re.compile(
    r"\b(?:EXP(?:IRY|IRES|IRATION|Y)?\.?|VALID\s+(?:TO|UNTIL|THRU|THROUGH)|"
    r"USE\s+BY|BEST\s+BEFORE|BIRTH(?:DAY)?|DOB|DUE\s+DATE|DELIVERY\s+DATE|PRINTED\s+ON)\b",
    re.IGNORECASE,
)
_TRANSACTION_DATE = re.compile(r"\b(?:DATE|BATE)\s*[:;.]", re.IGNORECASE)
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY_AFTER = re.compile(
    r"\s*[(,]?\s*(mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|"
    r"fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b",
    re.IGNORECASE,
)
_TIME = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)")
_AMOUNT = re.compile(
    r"(?<![\w.,+\-])(?:\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|"
    r"\d{1,9}(?:\.\d{1,2}|,\d{2})?)(?![\w.,])"
)
_TOTAL_LABEL = re.compile(
    r"^\W*(?:(?:GRAND|NET|NETT)\s+TOTAL|TOTAL(?:\s+(?:SALES|AMOUNT|AMT|DUE|PAYABLE))?"
    r"|AMOUNT\s+(?:DUE|PAYABLE|TO\s+PAY)|BALANCE\s+DUE)\b",
    re.IGNORECASE,
)
_NON_FINAL_TOTAL = re.compile(
    r"^\W*(?:SUB[\s-]*TOTAL\b|(?:(?:GRAND|NET|NETT)\s+)?TOTAL"
    r"(?:\s+(?:SALES|AMOUNT|AMT))?"
    r"(?!\s*\((?:GST|SST|TAX)\s*\d+(?:[.,]\d+)?%\))"
    r"\s*\(?\s*(?:TAX(?:ABLE)?|GST|SST|ITEMS?|QTY|"
    r"QUANTITY|DISCOUNT|SAVINGS?|CASH|CHANGE|TENDERED|EXCL(?:UDING|USIVE)?|BEFORE)\b)",
    re.IGNORECASE,
)
_MONEY_ONLY = re.compile(
    r"\s*[:=]?\s*(?:(?:SGD|MYR|RM|USD|EUR|GBP|AUD|CAD|IDR|S\$|US\$|[$€£])\s*)?[:=]?\s*"
    r"(?:\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,9}(?:\.\d{1,2}|,\d{2})?)\s*"
    r"(?:SGD|MYR|RM|USD|EUR|GBP|AUD|CAD|IDR)?\s*",
    re.IGNORECASE,
)
_CASH_PAYMENT = re.compile(
    r"^\W*CASH(?:\s+(?:TENDERED|RECEIVED|PAID))?\b", re.IGNORECASE
)
_CHANGE_PAYMENT = re.compile(r"^\W*CHANGE(?:\s+(?:DUE|RETURNED))?\b", re.IGNORECASE)
_CARD_PAYMENT = re.compile(
    r"^(?:DINERS|VISA|MASTER(?:CARD)?|AMEX|NETS|DEBIT|CREDIT)\b", re.I
)
_OTHER_PAYMENT = re.compile(
    r"^\W*(?:CARD|CREDIT|DEBIT|VISA|DINERS|MASTER(?:CARD)?|AMEX|PAYMENT|NETS|PAYNOW|"
    r"PAYPAL|GRABPAY|ALIPAY|WECHAT|CHEQUE|CHECK|CASH\s*BACK|SPLIT\s+TENDER|"
    r"PARTIAL\s+PAYMENT|GIFT\s+CARD|VOUCHER|STORE\s+CREDIT|E[-\s]?WALLET|"
    r"DIGITAL\s+WALLET)\b",
    re.IGNORECASE,
)
_TAX_SUMMARY = re.compile(
    r"^\W*(?:GST|SST|VAT|TAX)\s+(?:SUMMARY|BREAKDOWN)\b", re.IGNORECASE
)
_SALES_AMOUNT_TOTAL = re.compile(r"^\W*TOTAL\s+SALES\s+AMOUNT\b", re.IGNORECASE)
_TAX_AMOUNT = re.compile(
    r"^\W*(?:(?:TOTAL\s+)?(?:GST|SST|VAT|TAX)|SALES\s+TAX)\b", re.IGNORECASE
)
_ROUNDING = re.compile(
    r"^\W*ROUND(?:ING)?(?:\s+(?:ADJ(?:USTMENT)?|AMOUNT|OFF))?\b", re.IGNORECASE
)
_CURRENCY = re.compile(
    r"(?<![A-Z])(?:SGD|MYR|USD|EUR|GBP|AUD|CAD|JPY|IDR|THB|VND|CNY|HKD|RM)(?![A-Z])",
    re.IGNORECASE,
)
_HEADER_METADATA = re.compile(
    r"\b(?:TEL(?:EPHONE)?|FAX|GST|SST|REGISTRATION|CASHIER|INVOICE|RECEIPT|"
    r"DATE|TIME|TABLE|TERMINAL|THANK\s+YOU|FOR\s+SHOPPING|CARELINE|"
    r"PAYMENTS?\s+PROCESSED\s+BY|POWERED\s+BY)\b|"
    r"\b(?:CO\.?|COMPANY)\s+(?:NO\.?|REG\w*)\b|@|\bWWW\.",
    re.IGNORECASE,
)
_LEGAL_SUFFIX = re.compile(
    r"\b(?:SDN\.?\s+BHD\.?|PTE\.?\s+LTD\.?|LTD\.?|LIMITED|LLC|INC\.?|S/B|SB)\b",
    re.IGNORECASE,
)
_LEGAL_CONTINUATION = re.compile(
    r"^(?:CO\.?\s*)?(?:\([A-Z &.'-]{1,60}\)\s*)?"
    r"(?:SDN\.?\s+BHD\.?|PTE\.?\s+LTD\.?|LTD\.?|LIMITED|LLC|INC\.?)\s*$",
    re.IGNORECASE,
)
_REGISTRATION = re.compile(r"\s*[({\[]\s*\d[\dA-Z /-]{3,}[)}\]].*$", re.IGNORECASE)
_ADDRESS_START = re.compile(
    r"^(?:(?:NO\.?\s*\d|LOT\b|UNIT\b|JALAN\b|JLN\b|OFF\s+JALAN\b)|\d+\s*[,/])",
    re.IGNORECASE,
)
_HEADER_END = re.compile(
    r"\b(?:BILL\s+TO|SHIP\s+TO|SOLD\s+TO|CASHIER|DESCRIPTION\s+QTY)\b", re.IGNORECASE
)
_FINANCIAL_HEADER = re.compile(
    r"^(?:(?:GRAND|NET|NETT)\s+TOTAL|SUB[\s-]*TOTAL|TOTAL|CASH|CHANGE)\b", re.IGNORECASE
)
_FINANCIAL_QUALIFIER = re.compile(
    r"^(?:SALES|AMOUNT|AMT|DUE|PAYABLE|AFTER\s+ROUNDING|INCL\w*|EXCL\w*)\b",
    re.IGNORECASE,
)


def _validate_date_order(date_order: str) -> None:
    if date_order not in DATE_ORDERS:
        raise ValueError("date_order must be unambiguous, dayfirst or monthfirst")


def _date_from_parts(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_date(text: str, date_order: str) -> date | None:
    candidates: list[tuple[int, date]] = []
    for line in text.splitlines():
        if _OTHER_DATE.search(line):
            continue
        # An hour cannot double as the year in an overlapping month-first
        # date, e.g. "30 Dec 17 18:40". Keep a boundary where the time was.
        line, times = _TIME.subn("|", line)
        priority = int(bool(_TRANSACTION_DATE.search(line) or times))
        if priority:
            # Accept a wavy dash inside an otherwise numeric date only with
            # transaction context. The configured day/month policy still applies.
            line = re.sub(r"(?<=\d)~(?=\d{1,2}-\d{2}(?:\d{2})?\b)", "-", line)
        found: set[date] = set()
        for match in _YEAR_FIRST.finditer(line):
            year, month, day = map(int, match.groups())
            if parsed := _date_from_parts(year, month, day):
                found.add(parsed)
        for match in _YEAR_LAST.finditer(line):
            first, second, year = (
                int(value.upper().replace("O", "0")) for value in match.groups()
            )
            # A fixed, explicit century assumption keeps two-digit receipt
            # years reproducible: 00--99 mean 2000--2099.
            if len(match.group(3)) == 2:
                year += 2000
            if date_order == "dayfirst" or (
                date_order == "unambiguous" and (first > 12 or first == second)
            ):
                day, month = first, second
            elif date_order == "monthfirst" or (
                date_order == "unambiguous" and second > 12
            ):
                month, day = first, second
            else:
                # A printed weekday can distinguish the two readings of a date.
                # If both match, the ordinary conflict check still abstains.
                if weekday := _WEEKDAY_AFTER.match(line, match.end()):
                    expected = _WEEKDAYS.index(weekday[1][:3].lower())
                    for month, day in ((first, second), (second, first)):
                        parsed = _date_from_parts(year, month, day)
                        if parsed and parsed.weekday() == expected:
                            found.add(parsed)
                continue
            if parsed := _date_from_parts(year, month, day):
                found.add(parsed)
        for pattern in (_DAY_MONTH_NAME, _MONTH_NAME_DAY):
            for match in pattern.finditer(line):
                first, second, year_text = match.groups()
                if pattern is _DAY_MONTH_NAME:
                    day, month = int(first), _MONTHS[second[:3].lower()]
                else:
                    month, day = _MONTHS[first[:3].lower()], int(second)
                year = int(year_text) + (2000 if len(year_text) == 2 else 0)
                if parsed := _date_from_parts(year, month, day):
                    found.add(parsed)
        candidates.extend((priority, value) for value in found)
    if not candidates:
        return None
    priority = max(rank for rank, _ in candidates)
    found = {value for rank, value in candidates if rank == priority}
    return next(iter(found)) if len(found) == 1 else None


def _normalize_decimal_spacing(text: str) -> str:
    text = re.sub(r"(?<=\d)\s+([.,])(?=\d{2}(?!\d))", r"\1", text)
    return re.sub(r"(?<=\d)([.,])\s+(?=\d{2}(?!\d))", r"\1", text)


def _amount_text(text: str) -> str:
    text = _normalize_decimal_spacing(text)
    text = text.translate(str.maketrans({"−": "-", "﹣": "-", "－": "-"}))
    # Printed currency codes may touch the amount. Separate only recognized
    # monetary markers, not arbitrary letters or item codes.
    return _CURRENCY.sub(lambda match: f" {match.group()} ", text)


def _unsafe_amount_text(text: str) -> bool:
    marker = rf"(?:{_CURRENCY.pattern}|(?:S|SG|US)\$|[$€£])"
    if re.search(rf"[+-]\s*(?:{marker}\s*)*\d", text, re.IGNORECASE):
        return True
    if re.search(
        rf"\(\s*(?:{marker}\s*)*\d[\d.,\s]*(?:{marker}\s*)*\)", text, re.IGNORECASE
    ):
        return True
    previous = None
    for match in _AMOUNT.finditer(text):
        if previous is not None and text[previous.end() : match.start()].isspace():
            # Do not silently discard an unmarked integer from a split number
            # such as "1 234.50", or a possible quantity before another price.
            if any(
                "." not in token and "," not in token
                for token in (previous.group(), match.group())
            ):
                return True
        previous = match
        if re.search(r"[+\-]\s*$", text[: match.start()]) or re.match(
            r"\s*[-+]", text[match.end() :]
        ):
            return True
    return False


def _amounts(text: str) -> set[Decimal]:
    text = _amount_text(text)
    if _unsafe_amount_text(text):
        return set()
    values: set[Decimal] = set()
    for match in _AMOUNT.finditer(text):
        if text[match.end() :].lstrip().startswith("%"):
            continue
        token = match.group()
        # Do not turn an unmarked OCR token such as 3145 into 3145.00, or
        # hallucinate a missing decimal point. Whole-unit prices need a printed
        # monetary marker; decimal prices already provide that evidence.
        if (
            "." not in token
            and "," not in token
            and not (
                _CURRENCY.search(text) or "$" in text or "€" in text or "£" in text
            )
        ):
            continue
        if "," in token and "." not in token and len(token.rsplit(",", 1)[1]) == 2:
            token = token.replace(",", ".")
        else:
            token = token.replace(",", "")
        try:
            value = Decimal(token)
        except InvalidOperation:
            continue
        if value.is_finite() and 0 <= value <= Decimal("999999999.99"):
            values.add(value)
    return values


def _cash_settlement(lines: list[str]) -> Decimal | None:
    """Return an unambiguous cash-minus-change check, never a replacement total."""
    if any(_OTHER_PAYMENT.match(line) for line in lines):
        return None
    payments: list[Decimal] = []
    changes: list[Decimal] = []
    for line in lines:
        if _TAX_SUMMARY.match(line):
            break
        label = _CASH_PAYMENT.match(line)
        destination = payments
        if label is None:
            label = _CHANGE_PAYMENT.match(line)
            destination = changes
        if label is not None:
            tail = _normalize_decimal_spacing(line[label.end() :])
            if _MONEY_ONLY.fullmatch(tail) is None:
                return None
            values = _amounts(tail)
            if len(values) != 1:
                return None
            destination.append(next(iter(values)))
    if len(payments) != 1 or len(changes) != 1 or payments[0] < changes[0]:
        return None
    return payments[0] - changes[0]


def _rounding_adjustment(text: str) -> Decimal | None:
    # Only a complete, explicitly labelled decimal adjustment is accepted.
    # A tilde, unreadable sign, or several amounts is not repaired or guessed.
    match = re.fullmatch(
        r"\s*[:=]?\s*([+-]?\s*\d{1,3}(?:[.,]\s*\d{2}))\s*",
        text,
    )
    if match is None:
        return None
    return Decimal(re.sub(r"\s", "", match.group(1)).replace(",", "."))


def _sales_total_checks(
    lines: list[str],
    candidates: list[tuple[int, Decimal | None, int, bool]],
    priority: int,
) -> list[Decimal]:
    """Reconcile a sales amount, printed tax, and optional labelled rounding.

    This only resolves conflicting printed totals. It never synthesizes an
    unprinted total or uses a subtotal when the final total is unreadable.
    """
    checks: list[Decimal] = []
    for rank, base, start, _ in candidates:
        if (
            rank != priority
            or base is None
            or not _SALES_AMOUNT_TOTAL.match(lines[start])
        ):
            continue
        for final_rank, final, end, plain_total in candidates:
            if (
                final_rank != priority
                or final is None
                or not plain_total
                or end <= start
            ):
                continue
            taxes: list[Decimal] = []
            rounding: list[Decimal] = []
            valid = True
            for line in lines[start + 1 : end]:
                if _TAX_SUMMARY.match(line):
                    valid = False
                    break
                if label := _TAX_AMOUNT.match(line):
                    amounts = _amounts(line[label.end() :])
                    if len(amounts) != 1:
                        valid = False
                        break
                    taxes.append(next(iter(amounts)))
                elif label := _ROUNDING.match(line):
                    adjustment = _rounding_adjustment(line[label.end() :])
                    if adjustment is None:
                        valid = False
                        break
                    rounding.append(adjustment)
            if valid and len(taxes) == 1 and len(rounding) <= 1:
                checks.append(base + taxes[0] + sum(rounding, Decimal("0")))
    return checks


def _total_priority(label: str, tail: str) -> int:
    strong = bool(re.search(r"GRAND|\bDUE\b|PAYABLE", label, flags=re.IGNORECASE))
    rounded = bool(re.search(r"\b(?:AFTER\s+ROUNDING|ROUNDED)\b", tail, re.IGNORECASE))
    inclusive = bool(re.search(r"\bINCL(?:USIVE)?\b", tail, re.IGNORECASE))
    return 3 if rounded else 2 if strong else int(inclusive)


def _total_candidates(lines: list[str]) -> list[tuple[int, Decimal | None, int, bool]]:
    candidates: list[tuple[int, Decimal | None, int, bool]] = []
    in_tax_table = False
    for index, line in enumerate(lines):
        if _TAX_SUMMARY.match(line):
            in_tax_table = True
        if _NON_FINAL_TOTAL.match(line) or not (label := _TOTAL_LABEL.match(line)):
            continue
        tail = line[label.end() :]
        amounts = _amounts(tail)
        plain_total = label.group().strip(" :=|-~").upper() == "TOTAL"
        # A tax table may have its own TOTAL row with net and tax columns.
        # Outside an explicit table a multi-amount total remains ambiguous.
        if (
            in_tax_table
            and plain_total
            and re.fullmatch(
                r"\s*[:=]?\s*\d[\d,]*[.,]\d{2}(?:\s+\d[\d,]*[.,]\d{2})+", tail
            )
        ):
            continue
        if (
            not amounts
            and index + 1 < len(lines)
            and _MONEY_ONLY.fullmatch(_normalize_decimal_spacing(lines[index + 1]))
        ):
            amounts = _amounts(lines[index + 1])
        priority = _total_priority(label.group(), tail)
        candidates.append(
            (
                priority,
                next(iter(amounts)) if len(amounts) == 1 else None,
                index,
                plain_total,
            )
        )
    if len(candidates) == 2:
        rank, before, start, _ = candidates[0]
        final_rank, after, end, plain = candidates[1]
        # An inclusive total can precede the actual, rounded amount. Require
        # the two printed totals to reconcile exactly with a labelled adjustment.
        if (
            rank <= 1
            and final_rank == 0
            and plain
            and end == start + 2
            and (label := _ROUNDING.match(lines[start + 1]))
        ):
            adjustment = _rounding_adjustment(lines[start + 1][label.end() :])
            settlement = _cash_settlement(lines)
            if (
                before is None
                or adjustment is None
                or abs(adjustment) >= 1
                or before + adjustment != after
                or (settlement is not None and after != settlement)
            ):
                after = None
            candidates[-1] = (3, after, end, plain)
    return candidates


def _confirmed_payment(lines: list[str]) -> str | None:
    """Only accept a printed amount independently corroborated by the payment."""
    counted = [
        m[1]
        for line in lines
        if (m := re.match(r"^[1-9]\d{0,2}\s+TOTAL\b(.*)", line, re.I))
    ]
    if counted:
        payments = [
            line
            for line in lines
            if _OTHER_PAYMENT.match(line) or _CASH_PAYMENT.match(line)
        ]
        if (
            len(counted) != 1
            or len(payments) != 1
            or not (card := _CARD_PAYMENT.match(payments[0]))
        ):
            return None
        printed, paid = counted[0], payments[0][card.end() :]
        if not _MONEY_ONLY.fullmatch(paid):
            return None
        evidence = _amounts(paid)
    else:
        # Some tills print just a tax-inclusive subtotal, item count and payment.
        if not any(
            re.fullmatch(r"TOTAL (?:QTY|QUANTITY)\s*:?\s*\d+", line, re.I)
            for line in lines
        ):
            return None
        if not any(
            re.search(r"\b(?:GST|VAT|TAX) INCLUSIVE\b", line, re.I) for line in lines
        ):
            return None
        subtotals = [
            m[1]
            for line in lines
            if (m := re.match(r"^SUB[- ]?TOTAL\b(.*)", line, re.I))
        ]
        settlement = _cash_settlement(lines)
        if len(subtotals) != 1 or settlement is None:
            return None
        printed, evidence = subtotals[0], {settlement}
    if (
        _MONEY_ONLY.fullmatch(printed)
        and len(evidence) == 1
        and _amounts(printed) == evidence
    ):
        return format(next(iter(evidence)), ".2f")
    return None


def _parse_total(lines: list[str]) -> str | None:
    candidates = _total_candidates(lines)
    if not candidates:
        return _confirmed_payment(lines)
    priority = max(rank for rank, _, _, _ in candidates)
    final_values = {value for rank, value, _, _ in candidates if rank == priority}
    if None in final_values:
        return None
    if len(final_values) != 1:
        checks = _sales_total_checks(lines, candidates, priority)
        if (settled := _cash_settlement(lines)) is not None:
            checks.append(settled)
        supported = set(checks)
        if len(supported) != 1 or not supported.issubset(final_values):
            return None
        final_values = supported
    value = next(iter(final_values))
    assert value is not None
    return format(value.quantize(Decimal("0.01")), "f")


def _parse_currency(text: str) -> str | None:
    currencies = {
        "MYR" if match.group().upper() == "RM" else match.group().upper()
        for match in _CURRENCY.finditer(text)
    }
    if re.search(r"(?<![A-Z])(?:S|SG)\$", text, re.IGNORECASE):
        currencies.add("SGD")
    if re.search(r"(?<![A-Z])US\$", text, re.IGNORECASE):
        currencies.add("USD")
    return next(iter(currencies)) if len(currencies) == 1 else None


def _parse_merchant(lines: list[str]) -> str | None:
    # Prefer printed company names in the header. Registration numbers are
    # metadata, and a legal suffix on the next line can continue the name. No
    # reference merchant list, spelling correction or inferred words are used.
    candidates: list[tuple[bool, str]] = []
    address_seen = False
    header = lines[:12]
    for index, original in enumerate(header):
        if _HEADER_END.search(original):
            break
        line = _REGISTRATION.sub("", original).strip(" |:;_~•")
        if _ADDRESS_START.match(line):
            address_seen = True
            continue
        if financial := _FINANCIAL_HEADER.match(line):
            tail = line[financial.end() :].lstrip(" :=")
            if (
                not tail
                or tail[0].isdigit()
                or tail[0] in "$€£"
                or _CURRENCY.match(tail)
                or _FINANCIAL_QUALIFIER.match(tail)
            ):
                continue
        words = re.findall(r"[^\W\d_]+", line)
        letters = "".join(words)
        if (
            len(letters) < 3
            or len(line) > 200
            or len(set(letters.casefold())) < 3
            or not any(len(word) >= 3 for word in words)
            or sum(character.isdigit() for character in line) > len(letters)
            or _HEADER_METADATA.search(line)
        ):
            continue
        if line.upper() in {"WELCOME", "SALES", "CASH", "COPY", "CUSTOMER COPY"}:
            continue
        if index + 1 < len(header) and not _LEGAL_SUFFIX.search(line):
            continuation = _REGISTRATION.sub("", header[index + 1]).strip(" |:;_~•")
            if _LEGAL_CONTINUATION.fullmatch(continuation):
                line = f"{line} {continuation}"
        # A printed separator may be joined to the legal suffix or left
        # hanging at a line break. Preserve hyphens inside the business name.
        prefix, _, suffix = line.rpartition("-")
        if prefix and _LEGAL_CONTINUATION.fullmatch(suffix.strip()):
            line = f"{prefix.rstrip()} {suffix.strip()}"
        legal_name = bool(_LEGAL_SUFFIX.search(line))
        if _legal_only(line):
            continue
        if address_seen and not legal_name:
            continue
        if len(line) <= 200:
            candidates.append((legal_name, line))
    if not candidates:
        return None
    if legal := next((name for legal, name in candidates if legal), None):
        return legal
    # Background text can precede a shop logo. A matching website printed
    # elsewhere corroborates a header without inferring a name from a URL.
    sites = {
        domain.casefold()
        for line in lines
        for domain in re.findall(
            r"\bwww\.([a-z0-9-]{4,})\.(?:com|net|org|co|sg|my)\b", line, re.I
        )
    }
    corroborated = {
        name for _, name in candidates if name.casefold().replace(" ", "") in sites
    }
    if len(corroborated) == 1:
        return next(iter(corroborated))
    first = candidates[0][1]
    # A short mixed-case alphanumeric mark can be a handwritten/logo artifact.
    # Prefer a clear multiword uppercase header, never an address, in that case.
    if (
        re.fullmatch(r"[A-Za-z][A-Za-z0-9]{2,7}", first)
        and any(c.isdigit() for c in first)
        and any(c.islower() for c in first)
        and any(c.isupper() for c in first)
    ):
        for _, name in candidates[1:]:
            if (
                name.isupper()
                and len(re.findall(r"[A-Z]{2,}", name)) >= 3
                and not re.search(
                    r"\b(?:STREET|ROAD|AVENUE|LANE|MALL|FLOOR|BLOCK)\b", name
                )
            ):
                return name
    return first


def parse_receipt_text(
    text: str, *, date_order: DateOrder = "unambiguous"
) -> ExtractedReceipt:
    """Parse OCR text with fixed rules, returning null for unsupported fields.

    Two-digit years have the fixed interpretation 2000--2099. English month
    names are supported; ambiguous numeric day/month dates still abstain by
    default. Explicit ``dayfirst`` or ``monthfirst`` is a dataset assumption,
    not visual evidence. Expiry dates are ignored; transaction labels/times
    rank above unlabelled dates. Conflicting equal-priority values abstain.
    """
    _validate_date_order(date_order)
    if not isinstance(text, str):
        raise ValueError("OCR text must be a string")
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    return ExtractedReceipt(
        merchant_name=_parse_merchant(lines),
        transaction_date=_parse_date(text, date_order),
        currency=_parse_currency(text),
        total_amount=_parse_total(lines),
    )


def _legal_only(name: str | None) -> bool:
    if not name:
        return False
    classification = name.replace("{", "(").replace("}", ")").strip(" |:;_~•")
    return bool(_LEGAL_CONTINUATION.fullmatch(classification))
