"""The retention date of a document: the date custom field "Retain until".

A custom field of Paperless itself (name in PAPERLESS_RETENTION_FIELD), so people see,
filter and change it in Paperless. Two users of it:

- The person actions (person.py) keep what belongs to a document whose date lies ahead
  (its notes, its history) and report it as kept until that date (`legal_obligation`).
- The bridge job `retention` (jobs.py) fills the field from the operator's table
  PAPERLESS_RETENTION_RULES, one rule per document type: `<document type>=<years>`,
  separated by `;`. A document of a listed type without a date gets the 31 December of
  the year its creation date falls in, plus the years. A date a person set or changed is
  never touched, and nothing is deleted when a date passes: the field tells people what
  may go, the decision stays with them. Without rules the job does nothing and creates
  no field.

The table is the operator's: the examples in the README are examples, not legal advice.
"""

from __future__ import annotations

import datetime as _dt
import os
import re

FIELD_ENV = "PAPERLESS_RETENTION_FIELD"
RULES_ENV = "PAPERLESS_RETENTION_RULES"
DEFAULT_FIELD = "Retain until"
MAX_RULES = 100
MAX_YEARS = 100
_NAME = re.compile(r"\A[^\x00-\x1f\x7f=;]{1,128}\Z")


class RulesError(ValueError):
    """The table cannot be read; the message names the position, never a value."""

    reason = "bad_retention_rules"


def field_name(environ: dict | None = None) -> str:
    value = (os.environ if environ is None else environ).get(FIELD_ENV, "").strip()
    return value or DEFAULT_FIELD


def parse_rules(text: str | None) -> dict[str, int]:
    """document type name -> years, from `Type=10;Other type=6`. Empty -> {}."""
    rules: dict[str, int] = {}
    items = [item for item in (text or "").split(";") if item.strip()]
    if len(items) > MAX_RULES:
        raise RulesError(f"{RULES_ENV}: at most {MAX_RULES} rules")
    for position, item in enumerate(items, start=1):
        name, sep, years = item.partition("=")
        name, years = name.strip(), years.strip()
        if not sep or not _NAME.match(name) or not years.isdigit() \
                or not 1 <= int(years) <= MAX_YEARS:
            raise RulesError(f"{RULES_ENV}: rule {position} is not <document type>=<1..100>")
        if name.casefold() in {key.casefold() for key in rules}:
            raise RulesError(f"{RULES_ENV}: rule {position} repeats a document type")
        rules[name] = int(years)
    return rules


def until(created: _dt.date, years: int) -> _dt.date:
    """The end of the retention period: 31 December of the creation year plus `years`."""
    return _dt.date(created.year + years, 12, 31)


def dates_for(document_ids) -> dict[int, _dt.date]:
    """document id -> retention date, for the documents of `document_ids` that have one."""
    from documents.models import CustomField, CustomFieldInstance

    field = CustomField.objects.filter(name=field_name(), data_type="date").first()
    if field is None:
        return {}
    rows = CustomFieldInstance.objects.filter(
        field=field, document_id__in=list(document_ids), value_date__isnull=False,
    ).values_list("document_id", "value_date")
    return dict(rows)


def future(dates: dict[int, _dt.date], today: _dt.date | None = None) -> dict[int, _dt.date]:
    today = today or _dt.datetime.now(_dt.UTC).date()
    return {doc: when for doc, when in dates.items() if when > today}


def apply(environ: dict | None = None) -> dict:
    """The job: fill the field for documents of the listed types that have no date."""
    env = os.environ if environ is None else environ
    rules = parse_rules(env.get(RULES_ENV))
    if not rules:
        return {"rules": 0, "set": 0}
    from django.db import transaction
    from documents.models import (
        CustomField,
        CustomFieldInstance,
        Document,
        DocumentType,
    )

    name = field_name(env)
    with transaction.atomic():
        field, _created = CustomField.objects.get_or_create(
            name=name, defaults={"data_type": "date"})
        if field.data_type != "date":
            raise RulesError(f"{FIELD_ENV}: the custom field exists and is not a date field")
        types = {t.name.casefold(): t.pk for t in DocumentType.objects.all()}
        unknown = sum(1 for type_name in rules if type_name.casefold() not in types)
        filled: list[int] = []
        for type_name, years in rules.items():
            type_id = types.get(type_name.casefold())
            if type_id is None:
                continue
            # Documents in the trash count too: they come back with their date.
            missing = Document.global_objects.filter(document_type_id=type_id).exclude(
                custom_fields__field=field).values_list("pk", "created")
            rows = [CustomFieldInstance(field=field, document_id=pk,
                                        value_date=until(_as_date(created), years))
                    for pk, created in missing]
            CustomFieldInstance.objects.bulk_create(rows, batch_size=500)
            filled += [row.document_id for row in rows]
    from . import paperless

    paperless.reindex(filled, "paperless-bridge-jobs")
    return {"rules": len(rules), "set": len(filled), "unknown_types": unknown}


def _as_date(value) -> _dt.date:
    return value.date() if isinstance(value, _dt.datetime) else value
