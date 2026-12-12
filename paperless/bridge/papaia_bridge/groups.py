"""The Paperless groups the role sync maps to (PAPERLESS_BOOTSTRAP_GROUPS).

Paperless assigns a person signing in to the groups named in the token's `groups` claim
(PAPERLESS_SOCIAL_ACCOUNT_SYNC_GROUPS), but only to groups that already exist, and a
missing group fails silently. PAPERLESS_BOOTSTRAP_GROUPS names, comma separated, the
groups to create on start when they are missing, without any permission: the operator
grants the rights. An existing group, its permissions and its members are never
touched, and no group is ever removed.
"""

from __future__ import annotations

import re

ENV = "PAPERLESS_BOOTSTRAP_GROUPS"
# Realm role names as Keycloak and the token carry them; Django's Group.name holds 150.
_NAME = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9 ._@+-]{0,149}\Z")
MAX_GROUPS = 100


class GroupListError(ValueError):
    """The list is refused; nothing is created."""


def parse(value: str | None) -> list[str]:
    """The group names of `value`, in order, without repeats; [] for an empty value.

    Names are trimmed. A name of other characters, an empty item or more than
    MAX_GROUPS names refuse the whole list, so a typo never creates half of it."""
    if value is None or not value.strip():
        return []
    names: list[str] = []
    for position, raw in enumerate(value.split(","), start=1):
        name = raw.strip()
        if not name:
            raise GroupListError(f"{ENV}: item {position} is empty")
        if not _NAME.match(name):
            raise GroupListError(
                f"{ENV}: item {position} is not a group name (letters, digits and "
                "space . _ @ + -, starting with a letter or digit, at most 150 characters)"
            )
        if name not in names:
            names.append(name)
    if len(names) > MAX_GROUPS:
        raise GroupListError(f"{ENV}: more than {MAX_GROUPS} groups")
    return names


def ensure(names: list[str], correlation: str | None = None) -> dict:
    """Create the missing groups of `names`; {"created": n, "present": n}."""
    from django.contrib.auth.models import Group
    from django.db import transaction

    from . import log

    created = 0
    with transaction.atomic():
        existing = set(Group.objects.filter(name__in=names).values_list("name", flat=True))
        for name in names:
            if name in existing:
                continue
            Group.objects.create(name=name)
            created += 1
            log.audit(
                "paperless-bridge-jobs", "groups.create",
                object_ref={"type": "group", "id": name}, correlation=correlation,
            )
    return {"created": created, "present": len(names) - created}
