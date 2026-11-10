from __future__ import annotations

from app.domain.entities import Resource
from app.domain.team import build_roster, roster_fingerprint
from tests.builders import project


def test_roster_from_workbook_emails_and_names() -> None:
    p = project(resources=(Resource("raj", "Raj Kumar", aliases=("Raj",)),))
    roster = build_roster(
        p,
        emails=["Raj.Kumar@corp.com", "kalaivani.v@corp.com", "hariharan.d@corp.com"],
        names_seen=["Hari", "Ganesh  Ram", "Kalai"],
    )
    keys = [r.key for r in roster.resources]
    assert keys == ["raj", "kalaivani_v", "hariharan_d", "ganesh_ram"]
    kalai = roster.resource("kalaivani_v")
    assert kalai is not None and kalai.display_name == "Kalaivani V" and kalai.email == "kalaivani.v@corp.com"
    assert kalai.aliases == ("Kalaivani",)
    outsider = roster.resource("ganesh_ram")
    assert outsider is not None and outsider.role == "Not in team list"


def test_known_person_by_name_is_not_duplicated_from_email() -> None:
    p = project(resources=(Resource("raj", "Raj Kumar"),))
    roster = build_roster(p, ["raj.kumar@corp.com"], [])
    assert [r.key for r in roster.resources] == ["raj"]


def test_standup_names_join_the_roster() -> None:
    roster = build_roster(project(), (), (), standup_names=["Florina M", "Raj"])
    added = roster.resource("florina_m")
    assert added is not None and added.role == "From standup MOM" and added.expected_in_standup
    assert len(roster.resources) == 4  # Raj already known


def test_resolve_person_prefix_matching() -> None:
    p = project(resources=(Resource("srinivasu", "Srinivasu P"), Resource("kalaivani", "Kalaivani V"),
                           Resource("hariharan", "Hariharan D"), Resource("harish", "Harish K")))
    assert p.resolve_person("Srini").key == "srinivasu"  # type: ignore[union-attr]
    assert p.resolve_person("Kalai").key == "kalaivani"  # type: ignore[union-attr]
    assert p.resolve_person("Hariharan").key == "hariharan"  # type: ignore[union-attr]
    assert p.resolve_person("Hari") is None  # prefix of both Hariharan and Harish
    assert p.resolve_person("Sri") is None  # too short for prefix matching
    assert p.resolve_person("") is None


def test_roster_fingerprint_changes_with_aliases() -> None:
    base = project()
    assert roster_fingerprint(base) == roster_fingerprint(project())
    changed = project(resources=(*base.resources, Resource("new", "New Person")))
    assert roster_fingerprint(changed) != roster_fingerprint(base)
