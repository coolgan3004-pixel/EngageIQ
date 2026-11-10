"""Automatic team roster for auto-discovered projects (no manual onboarding).

Sources, strongest first: configured team (aliases, roles, critical flags) -> workbook "Users"
emails (the official team list) -> names seen in sprint sheets (developers, leave columns).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace

from app.domain.entities import Project, Resource, normalize_name

_KEY = re.compile(r"[^a-z0-9]+")


def _key(text: str) -> str:
    return _KEY.sub("_", text.lower()).strip("_")


def _title(local_part: str) -> str:
    return " ".join(p.capitalize() for p in re.split(r"[._-]+", local_part) if p)


def roster_fingerprint(project: Project) -> str:
    """Changes whenever names/aliases change, so MOMs are re-read with the new roster."""
    import hashlib

    parts = sorted(f"{r.key}:{r.display_name}:{','.join(r.aliases)}:{r.expected_in_standup}" for r in project.resources)
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:8]


def build_roster(
    project: Project,
    emails: Iterable[str],
    names_seen: Iterable[str],
    standup_names: Iterable[str] = (),
) -> Project:
    resources = list(project.resources)
    working = project

    def add(resource: Resource) -> None:
        nonlocal working
        resources.append(resource)
        working = replace(working, resources=tuple(resources))

    known_emails = {r.email.lower() for r in resources if r.email}
    not_people = {normalize_name(project.name), normalize_name(project.code.replace("-", " "))}
    if project.folder:
        not_people.add(normalize_name(project.folder))
    for email in emails:
        email = email.lower()
        if email in known_emails:
            continue
        local = email.split("@", 1)[0]
        name = _title(local)
        existing = working.resolve_person(name)
        if existing is not None:
            continue
        add(Resource(key=_key(local), display_name=name, email=email,
                     aliases=(name.split(" ")[0],), expected_in_standup=True))
        known_emails.add(email)
    for raw in standup_names:
        name = " ".join(raw.split())
        if not normalize_name(name) or normalize_name(name) in not_people or working.resolve_person(name) is not None:
            continue
        # Gives updates in the standup but is missing from the workbook team list.
        add(Resource(key=_key(name), display_name=name, expected_in_standup=True, role="From standup MOM"))
    for raw in names_seen:
        name = " ".join(raw.split())
        if not normalize_name(name) or normalize_name(name) in not_people or working.resolve_person(name) is not None:
            continue
        # Not on the official team list (client/onsite or former member). Counted in standup
        # metrics only if they actually appear in the MOMs.
        add(Resource(key=_key(name), display_name=name, expected_in_standup=True,
                     role="Not in team list"))
    return working
