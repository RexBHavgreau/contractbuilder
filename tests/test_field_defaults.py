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
        ("days", "after", "February 1, 2025"),
        ("days", "before", "January 30, 2025"),
        ("weeks", "after", "February 7, 2025"),
        ("weeks", "before", "January 24, 2025"),
        ("years", "after", "January 31, 2026"),
        ("years", "before", "January 31, 2024"),
    ],
)
def test_day_week_and_year_offsets(unit, direction, expected):
    value, note = defaults.calculate_starting_value(
        "Deadline", {"Deadline": offset("Effective Date", 1, unit, direction)},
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



def test_fill_in_form_recalculates_until_the_target_is_manually_edited():
    from types import SimpleNamespace

    from simple_app import WordTemplateFiller

    rules = {
        "signing deadline": offset(
            "Effective Date", amount=1, unit="months", direction="after"
        ),
        "review date": offset(
            "Signing Deadline", amount=1, unit="days", direction="after"
        ),
    }

    class Control:
        def __init__(self, name, value="", rule=None):
            self.field = SimpleNamespace(name=name)
            self.value = value
            self.starting_value_rule = rule
            self.manually_edited = False
            self.note = ""

        def get(self):
            return self.value

        def set_calculated(self, value):
            self.value = value

        def show_starting_note(self, note):
            self.note = note

    source = Control("Effective Date")
    target = Control("Signing Deadline", rule=rules["signing deadline"])
    dependent = Control("Review Date", rule=rules["review date"])
    form = object.__new__(WordTemplateFiller)
    form.inputs = [source, target, dependent]
    form.publisher_store = SimpleNamespace(
        field_starting_value_rules=lambda: rules
    )
    form.collect_values = lambda: {
        control.field.name: control.get() for control in form.inputs
    }

    form._refresh_starting_values()
    assert target.get() == ""
    assert target.note == "Enter Effective Date first."

    source.value = "January 31, 2025"
    form._refresh_starting_values()
    assert target.get() == "February 28, 2025"
    assert dependent.get() == "March 1, 2025"

    # Once the user edits the result, later source edits leave it untouched.
    target.value = "March 15, 2025"
    target.manually_edited = True
    source.value = "February 1, 2025"
    form._refresh_starting_values()
    assert target.get() == "March 15, 2025"
    assert dependent.get() == "March 16, 2025"

    # Even a deliberate manual blank must not be silently refilled by a
    # downstream rule that depends on this field.
    target.value = ""
    form._refresh_starting_values()
    assert target.get() == ""
    assert dependent.get() == ""
    assert dependent.note == "Enter Signing Deadline first."

    # The Recalculate action clears that override and applies both rules.
    form._recalculate_starting_value("Signing Deadline")
    assert target.get() == "March 1, 2025"
    assert dependent.get() == "March 2, 2025"
    assert target.manually_edited is False



def test_unambiguous_day_first_numeric_date_keeps_its_order():
    value, note = defaults.calculate_starting_value(
        "Deadline",
        {"Deadline": offset("Effective Date", 1, "days", "after")},
        {"Effective Date": "31/01/2025"},
    )
    assert value == "01/02/2025"
    assert note == ""


def test_typed_today_source_uses_the_evaluation_date():
    value, note = defaults.calculate_starting_value(
        "Deadline",
        {"Deadline": offset("Effective Date", 1, "days", "after")},
        {"Effective Date": "today"},
        today=date(2026, 12, 1),
    )
    assert value == "December 2, 2026"
    assert note == ""



def test_assembly_fill_in_form_recalculates_and_respects_manual_edits():
    from types import SimpleNamespace

    from assembly_document_window import AssemblyDocumentWindow

    rule = offset("Effective Date", amount=1, unit="months", direction="after")

    class Control:
        def __init__(self, name, value="", starting_rule=None):
            self.field = SimpleNamespace(name=name)
            self.value = value
            self.starting_value_rule = starting_rule
            self.manually_edited = False
            self.note = ""

        def get(self):
            return self.value

        def set_calculated(self, value):
            self.value = value

        def show_starting_note(self, note):
            self.note = note

    source = Control("Effective Date")
    target = Control("Signing Deadline", starting_rule=rule)
    form = object.__new__(AssemblyDocumentWindow)
    form.inputs = [source, target]
    form.app = SimpleNamespace(
        publisher_store=SimpleNamespace(
            field_starting_value_rules=lambda: {"signing deadline": rule}
        )
    )
    form.collect_values = lambda: {
        control.field.name: control.get() for control in form.inputs
    }

    source.value = "01/31/2025"
    form._refresh_starting_values()
    assert target.get() == "02/28/2025"

    target.value = "03/15/2025"
    target.manually_edited = True
    source.value = "02/01/2025"
    form._refresh_starting_values()
    assert target.get() == "03/15/2025"

    form._recalculate_starting_value("Signing Deadline")
    assert target.get() == "03/01/2025"
