from __future__ import annotations

from datetime import date

import pytest

from app.domain.entities import Resource
from app.domain.value_objects import WorkingCalendar
from tests.builders import project


def test_working_days_exclude_weekends_and_holidays() -> None:
    cal = WorkingCalendar(holidays=frozenset({date(2025, 3, 5)}))
    days = cal.working_days(date(2025, 3, 3), date(2025, 3, 9))
    assert days == [date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 6), date(2025, 3, 7)]


def test_add_working_days_skips_weekend() -> None:
    cal = WorkingCalendar()
    assert cal.add_working_days(date(2025, 3, 7), 1) == date(2025, 3, 10)
    assert cal.add_working_days(date(2025, 3, 8), 0) == date(2025, 3, 10)


def test_previous_working_days_most_recent_first() -> None:
    cal = WorkingCalendar()
    assert cal.previous_working_days(date(2025, 3, 10), 2) == [date(2025, 3, 10), date(2025, 3, 7)]


def test_custom_working_week() -> None:
    cal = WorkingCalendar(working_weekdays=frozenset({6, 0, 1, 2, 3}))  # Sun-Thu
    assert cal.is_working_day(date(2025, 3, 9))  # Sunday
    assert not cal.is_working_day(date(2025, 3, 7))  # Friday


def test_calendar_requires_working_days() -> None:
    with pytest.raises(ValueError):
        WorkingCalendar(working_weekdays=frozenset())


def test_resolve_person_by_alias_full_name_and_first_name() -> None:
    p = project()
    assert p.resolve_person("Kalai").key == "kalai"  # type: ignore[union-attr]
    assert p.resolve_person("Kalaivani V").key == "kalai"  # type: ignore[union-attr]
    assert p.resolve_person("raj").key == "raj"  # type: ignore[union-attr]
    assert p.resolve_person("Nobody") is None


def test_resolve_person_ambiguous_returns_none() -> None:
    p = project(resources=(Resource("a", "Raj One"), Resource("b", "Raj Two")))
    assert p.resolve_person("Raj") is None


def test_contact_label_uses_configured_person() -> None:
    p = project()
    assert p.contact_label("tech_lead") == "Tech Lead - Tom"
    assert p.contact_label("client_po") == "Client PO"
