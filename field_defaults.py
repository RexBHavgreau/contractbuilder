"""Pure rules for calculating visible starting values in fill-in forms (T-058-B).

Rules are data, not formulas: a field can use today's date, copy another
field, or offset another date by a whole number of days, weeks, months or years.
No Tkinter or database access lives in this module.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import json
import re
from typing import Mapping


DATE_UNITS = ("days", "weeks", "months", "years")
DATE_DIRECTIONS = ("before", "after")
DATE_FORMATS = ("date", "date-formal", "date-short")


def normalize_field_name(value: object) -> str:
    """Match field names despite capitals, punctuation or spacing."""
    value = re.sub(r"['’]s\b", "", str(value or "").casefold())
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def normalize_rule(rule, target_field: str | None = None) -> dict | None:
    """Validate a user-selected rule and return its small, stable data shape."""
    if rule is None or rule == "" or rule == {}:
        return None
    if not isinstance(rule, Mapping):
        raise ValueError("Choose a valid starting-value rule.")

    kind = str(rule.get("kind") or "").strip().casefold()
    if kind == "today":
        return {"kind": "today"}

    source = str(rule.get("source_field") or "").strip()
    if not source:
        raise ValueError("Choose the field to use as the source.")
    if target_field and normalize_field_name(source) == normalize_field_name(target_field):
        raise ValueError("A field cannot use itself as its starting-value source.")

    if kind == "same_as":
        return {"kind": "same_as", "source_field": source}

    if kind == "date_offset":
        amount = rule.get("amount")
        if isinstance(amount, bool):
            raise ValueError("Enter a whole-number date offset.")
        try:
            numeric_amount = int(str(amount).strip())
        except (TypeError, ValueError):
            raise ValueError("Enter a whole-number date offset.") from None
        if str(amount).strip() != str(numeric_amount) or numeric_amount < 1:
            raise ValueError("Enter a whole-number date offset greater than zero.")
        unit = str(rule.get("unit") or "").strip().casefold()
        direction = str(rule.get("direction") or "").strip().casefold()
        if unit not in DATE_UNITS:
            raise ValueError("Choose days, weeks, months or years.")
        if direction not in DATE_DIRECTIONS:
            raise ValueError("Choose before or after.")
        return {
            "kind": "date_offset",
            "source_field": source,
            "amount": numeric_amount,
            "unit": unit,
            "direction": direction,
        }

    raise ValueError("Choose today, the same as another field, or a date offset.")


def encode_rule(rule) -> str:
    """Serialize a checked rule; an empty string means no rule."""
    clean = normalize_rule(rule)
    return json.dumps(clean, ensure_ascii=False) if clean else ""


def decode_rule(stored) -> dict | None:
    """Read a stored rule; blank or damaged data safely means no rule."""
    if isinstance(stored, Mapping):
        try:
            return normalize_rule(stored)
        except ValueError:
            return None
    if not stored:
        return None
    try:
        parsed = json.loads(str(stored))
        return normalize_rule(parsed)
    except (TypeError, ValueError):
        return None


def _month_add(source: date, months: int) -> date:
    """Add whole months, clamping the day to the destination month's end."""
    month_index = source.year * 12 + source.month - 1 + months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(source.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _add_offset(source: date, amount: int, unit: str, direction: str) -> date:
    signed = amount if direction == "after" else -amount
    if unit == "days":
        return source + timedelta(days=signed)
    if unit == "weeks":
        return source + timedelta(weeks=signed)
    if unit == "months":
        return _month_add(source, signed)
    return _month_add(source, signed * 12)


def _parse_date(value, today: date | None = None) -> date:
    """Read common US, ISO, month-name and formal Word date spellings."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    source = str(value or "").strip()
    if not source:
        raise ValueError("The source date is blank.")
    if source.casefold() == "today":
        return today or date.today()

    source = re.sub(r"\s+0?0:00(:00)?$", "", source)
    source = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", source, flags=re.I)
    source = re.sub(r"\b(the|day|of)\b", " ", source, flags=re.I)
    source = re.sub(r"[,\s]+", " ", source).strip()
    iso = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", source)
    if iso:
        year, month, day = map(int, iso.groups())
        return date(year, month, day)
    us = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", source)
    if us:
        month, day, year = map(int, us.groups())
        if year < 100:
            year += 2000
        # Prefer US month/day order, but recognize an unambiguous day-first
        # date such as 31/01/2025 when the first number cannot be a month.
        if month > 12 and day <= 12 and month <= 31:
            return date(year, day, month)
        return date(year, month, day)

    parts = re.findall(r"[a-z]+|\d+", source.casefold())
    month_lookup = {}
    for month in range(1, 13):
        month_lookup[calendar.month_name[month].casefold()] = month
        month_lookup[calendar.month_abbr[month].casefold().rstrip(".")] = month
    months = [month_lookup[p.rstrip(".")] for p in parts if p.rstrip(".") in month_lookup]
    numbers = [int(part) for part in parts if part.isdigit()]
    if len(months) == 1 and len(numbers) == 2:
        years = [number for number in numbers if number > 31]
        days = [number for number in numbers if number <= 31]
        if len(years) == 1 and len(days) == 1:
            return date(years[0], months[0], days[0])
    raise ValueError("That source is not a readable date.")


def _case_like(value: str, sample: str) -> str:
    if sample.isupper():
        return value.upper()
    if sample.islower():
        return value.lower()
    if sample[:1].isupper():
        return value[:1].upper() + value[1:].lower()
    return value


def _ordinal(day: int) -> str:
    if 10 <= day % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def format_date_like(source: str, value: date) -> str:
    """Render a result in the same recognizable style as its source date."""
    source = str(source or "").strip()
    iso = re.fullmatch(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})", source)
    if iso:
        year_width, separator, month_width, day_width = (
            len(iso.group(1)), iso.group(2), len(iso.group(3)), len(iso.group(4))
        )
        return (
            f"{value.year:0{year_width}d}{separator}"
            f"{value.month:0{month_width}d}{separator}{value.day:0{day_width}d}"
        )
    us = re.fullmatch(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{2}|\d{4})", source)
    if us:
        first_width, separator, second_width, year_width = (
            len(us.group(1)), us.group(2), len(us.group(3)), len(us.group(4))
        )
        year = value.year % 100 if year_width == 2 else value.year
        if int(us.group(1)) > 12 and int(us.group(3)) <= 12:
            return (
                f"{value.day:0{first_width}d}{separator}"
                f"{value.month:0{second_width}d}{separator}{year:0{year_width}d}"
            )
        return (
            f"{value.month:0{first_width}d}{separator}"
            f"{value.day:0{second_width}d}{separator}{year:0{year_width}d}"
        )

    formal = re.fullmatch(
        r"(\d{1,2})(st|nd|rd|th)\s+day\s+of\s+([A-Za-z]+)(\.?),?\s+(\d{4})",
        source, flags=re.I,
    )
    if formal:
        month = _case_like(calendar.month_name[value.month], formal.group(3))
        return f"{_ordinal(value.day)} day of {month}, {value.year}"

    month_first = re.fullmatch(
        r"([A-Za-z]+)(\.?)\s+(\d{1,2})(st|nd|rd|th)?[,]?\s+(\d{4})",
        source, flags=re.I,
    )
    if month_first:
        sample = month_first.group(1)
        abbreviated = bool(month_first.group(2)) or len(sample) <= 3
        month = calendar.month_abbr[value.month] if abbreviated else calendar.month_name[value.month]
        month = _case_like(month, sample)
        punctuation = "." if month_first.group(2) else ""
        day = _ordinal(value.day) if month_first.group(4) else str(value.day)
        return f"{month}{punctuation} {day}, {value.year}"

    day_first = re.fullmatch(
        r"(\d{1,2})(st|nd|rd|th)?\s+([A-Za-z]+)(\.?),?\s+(\d{4})",
        source, flags=re.I,
    )
    if day_first:
        sample = day_first.group(3)
        abbreviated = bool(day_first.group(4)) or len(sample) <= 3
        month = calendar.month_abbr[value.month] if abbreviated else calendar.month_name[value.month]
        month = _case_like(month, sample)
        punctuation = "." if day_first.group(4) else ""
        day = _ordinal(value.day) if day_first.group(2) else str(value.day)
        return f"{day} {month}{punctuation} {value.year}"

    return f"{calendar.month_name[value.month]} {value.day}, {value.year}"


def calculate_starting_value(
    field_name: str,
    rules: Mapping[str, object],
    values: Mapping[str, object],
    today: date | None = None,
) -> tuple[str | None, str]:
    """Return (visible value, plain note); blank or invalid inputs never raise.

    A nonblank value already entered for a source field takes precedence over
    that source field's own rule. If it is blank, the source's rule is resolved
    recursively. Recursion detects both direct self-references and longer loops.
    """
    rule_map = {
        normalize_field_name(name): decode_rule(rule)
        for name, rule in (rules or {}).items()
    }
    value_map = {
        normalize_field_name(name): value
        for name, value in (values or {}).items()
    }
    target_key = normalize_field_name(field_name)
    target_rule = rule_map.get(target_key)
    if not target_rule:
        return None, "No starting-value rule is set for this field."
    current_day = today or date.today()

    def existing_value(name: str):
        value = value_map.get(normalize_field_name(name))
        if value is None or not str(value).strip():
            return None
        return str(value)

    def resolve_source(name: str, stack: set[str]):
        current = existing_value(name)
        if current is not None:
            return current, ""
        key = normalize_field_name(name)
        source_rule = rule_map.get(key)
        if source_rule is None:
            return None, f"Enter {name} first."
        return evaluate(name, source_rule, stack)

    def evaluate(name: str, rule_data: dict, stack: set[str]):
        key = normalize_field_name(name)
        if key in stack:
            return None, "These starting-value rules form a loop."
        stack.add(key)
        kind = rule_data["kind"]
        if kind == "today":
            return format_date_like("", current_day), ""
        source_name = rule_data["source_field"]
        source_key = normalize_field_name(source_name)
        if source_key == key:
            return None, "A field cannot use itself as its starting-value source."
        if source_key in stack:
            return None, "These starting-value rules form a loop."
        source_value, note = resolve_source(source_name, stack)
        if source_value is None:
            return None, note or f"Enter {source_name} first."
        if kind == "same_as":
            return source_value, ""
        try:
            source_date = _parse_date(source_value, today=current_day)
            result_date = _add_offset(
                source_date, rule_data["amount"], rule_data["unit"], rule_data["direction"]
            )
        except (ValueError, OverflowError):
            return None, f"The date in {source_name} could not be read."
        return format_date_like(source_value, result_date), ""

    return evaluate(field_name, target_rule, set())
