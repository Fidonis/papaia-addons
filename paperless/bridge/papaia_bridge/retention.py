"""The retention date of a document: the custom field RETENTION_FIELD ("Retain until").

A date field of Paperless itself, so people see and change it in Paperless. The person
actions keep what belongs to a document whose date lies in the future (its notes, its
history) and report it as kept until that date (`legal_obligation`).
"""

from __future__ import annotations

import datetime as _dt
import os

FIELD_ENV = "PAPERLESS_RETENTION_FIELD"
DEFAULT_FIELD = "Retain until"


def field_name(environ: dict | None = None) -> str:
    value = (os.environ if environ is None else environ).get(FIELD_ENV, "").strip()
    return value or DEFAULT_FIELD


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
    return {doc: until for doc, until in dates.items() if until > today}
