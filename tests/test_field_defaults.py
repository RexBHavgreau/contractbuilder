"""Tests for calculated starting values (T-058-B)."""
from datetime import date

import pytest

import field_defaults as defaults


def offset(source, amount=1, unit="months", direction="after"):
    return {
        "kind": "date_offset", "source_field": source,
        "amount": amount, "unit": unit, "direction": direction,
    }


def test_month_offsets_clamp_to_the_last_day_of_shorter_months():
    value, note = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date")},
        {"Effective Date": "January 31, 2025"},
        today=date(2025, 1, 1),
    )
    assert value == "February 28, 2025"
    assert note == ""


def test_month_and_year_offsets_respect_leap_years():
    month_value, _ = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date")},
        {"Effective Date": "January 31, 2024"},
    )
    leap_value, _ = defaults.calculate_starting_value(
        "Next year", {"Next year": offset("Leap day", unit="years")},
        {"Leap day": "February 29, 2024"},
    )
    assert month_value == "February 29, 2024"
    assert leap_value == "February 28, 2025"


@pytest.mark.parametrize(
    "unit,direction,expected",
    [
        ("days", "after", "February 2, 2025"),
        ("days", "before", "January 30, 2025"),
        ("weeks", "after", "February 7, 2025"),
        ("weeks", "before", "January 24, 2025"),
        ("years", "after", "January 31, 2026"),
        ("years", "before", "January 31, 2024"),
    ],
)
def test_day_week_and_year_offsets(unit, direction, expected):
    value, note = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date", 2 if unit == "weeks" else 1, unit, direction)},
        {"Effective Date": "January 31, 2025"},
    )
    assert value == expected
    assert note == ""


def test_numeric_and_formal_source_formats_are_preserved():
    numeric, _ = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date", 1, "days", "after")},
        {"Effective Date": "01/31/2025"},
    )
    formal, _ = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date", 1, "days", "after")},
        {"Effective Date": "31st day of January, 2025"},
    )
    assert numeric == "02/01/2025"
    assert formal == "1st day of February, 2025"


def test_same_as_copies_the_other_field_without_changing_its_text():
    value, note = defaults.calculate_starting_value(
        "Copy", {"Copy": {"kind": "same_as", "source_field": "Source"}},
        {"Source": "  The exact wording  "},
    )
    assert value == "  The exact wording  "
    assert note == ""


def test_today_uses_the_injected_date():
    value, note = defaults.calculate_starting_value(
        "Signed Date", {"Signed Date": {"kind": "today"}}, {},
        today=date(2026, 12, 1),
    )
    assert value == "December 1, 2026"
    assert note == ""


@pytest.mark.parametrize("source", ["", "   ", "not a date", "February 30, 2025"])
def test_blank_or_unreadable_source_has_no_value_and_a_plain_note(source):
    value, note = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date")},
        {"Effective Date": source},
    )
    assert value is None
    assert "Effective Date" in note
    assert "<" not in note and "{" not in note


def test_a_field_cannot_use_itself():
    value, note = defaults.calculate_starting_value(
        "Effective Date",
        {"Effective Date": offset("Effective Date")},
        {},
    )
    assert value is None
    assert "cannot use itself" in note


def test_a_chain_of_rules_that_loops_is_reported_without_a_value():
    rules = {
        "First": offset("Second"),
        "Second": offset("First"),
    }
    value, note = defaults.calculate_starting_value("First", rules, {})
    assert value is None
    assert "form a loop" in note


def test_a_manual_source_value_breaks_a_rule_loop():
    rules = {
        "First": offset("Second"),
        "Second": offset("First"),
    }
    value, note = defaults.calculate_starting_value(
        "First", rules, {"Second": "January 31, 2025"}
    )
    assert value == "February 28, 2025"
    assert note == ""


def test_rule_validation_rejects_self_references_and_malformed_offsets():
    with pytest.raises(ValueError, match="cannot use itself"):
        defaults.normalize_rule(
            {"kind": "same_as", "source_field": "Signing Date"},
            target_field="Signing Date",
        )
    with pytest.raises(ValueError, match="whole-number"):
        defaults.normalize_rule(
            {"kind": "date_offset", "source_field": "Effective Date",
             "amount": "1.5", "unit": "days", "direction": "after"}
        )
    with pytest.raises(ValueError, match="Choose days"):
        defaults.normalize_rule(
            {"kind": "date_offset", "source_field": "Effective Date",
             "amount": 1, "unit": "fortnights", "direction": "after"}
        )


def test_rule_json_round_trip_and_damaged_data_fallback():
    rule = offset("Effective Date", 10, "days", "before")
    assert defaults.decode_rule(defaults.encode_rule(rule)) == rule
    assert defaults.decode_rule("{damaged") is None
    assert defaults.encode_rule(None) == ""
