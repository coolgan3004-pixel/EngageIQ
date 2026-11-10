from __future__ import annotations

from app.domain.enums import WorkState
from app.presentation.api.presenters import items_json, people_json
from tests.builders import item


def test_people_json_groups_current_sprint_status_by_person() -> None:
    items = [
        item("A-1", WorkState.DONE, 3, assignees=("kalai",)),
        item("A-2", WorkState.IN_TESTING, 5, assignees=("kalai",)),
        item("A-3", WorkState.IN_PROGRESS, 2, assignees=("srini",), is_blocked=True),
        item("A-4", WorkState.NOT_STARTED, 1, assignees=()),
    ]
    names = {"kalai": "Kalaivani V", "srini": "Srinivasu P"}
    people = {p["name"]: p for p in people_json(items, names)}
    assert list(people) == ["Kalaivani V", "Srinivasu P", "Unassigned"]  # unassigned last
    kalai = people["Kalaivani V"]
    assert kalai["items"] == 2 and kalai["points"] == 8 and kalai["done_points"] == 3
    assert kalai["states"]["done"] == 1 and kalai["states"]["in_testing"] == 1
    assert [o["id"] for o in kalai["open_items"]] == ["A-2"]
    assert people["Srinivasu P"]["blocked"] == 1 and people["Unassigned"]["key"] is None
    rows = {r["id"]: r for r in items_json(items, names)}
    assert rows["A-3"]["assignee_names"] == ["Srinivasu P"] and rows["A-4"]["assignee_names"] == []
