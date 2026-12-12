"""The retention date of a document: the date custom field "Retain until".

A custom field of Paperless itself (name in PAPERLESS_RETENTION_FIELD, default "Retain
until", data type date), so people see, filter and change it in Paperless. The bridge
jobs create it at every start when it is missing (`ensure_field`, idempotent), also
without a table.

The operator's retention table (TABLE_PATH, mounted read-only from
PAPERLESS_RETENTION_TABLE_FILE, default the add-on's `retention.yaml`) is the format of
paperless-mcp-rbac's PAPERLESS_RETENTION_TABLE, so one file serves both:

    document_types:
      12: 10   # booking records (document type id: whole years, 1 to 200)

A file with comments only, or `document_types:` without entries, is an empty table. A
key given twice, a key that is no document type id, a period out of range or any other
key is refused (`TableError`): the jobs' start task `retention-field` fails with the
reason, so the jobs' health shows it, and nothing is filled.

Users of the date:

- Filing (`fill_one`, Paperless' post-consume script `bridge/post-consume`): a new
  document of a listed type gets the 31 December of the year its creation date falls in,
  plus the years. It runs after Paperless stored the document and never fails the
  consumption; a document it missed is filled by the repair pass.
- The repair pass (`apply`, bridge job `retention`, daily while the table lists types):
  the same for every document of a listed type without a date.
- The person actions (person.py) keep the notes on a document whose date lies ahead.

A date that is set is never changed or lowered, by neither of them: a date a person set
stays, and a changed table applies to documents filed afterwards. Nothing is deleted
when a date passes. The table is the operator's: the examples are not legal advice.
"""

from __future__ import annotations

import datetime as _dt
import os
import sys
from pathlib import Path

FIELD_ENV = "PAPERLESS_RETENTION_FIELD"
TABLE_ENV = "PAPERLESS_RETENTION_TABLE"
DEFAULT_FIELD = "Retain until"
TABLE_PATH = "/etc/papaia/retention.yaml"
MAX_TABLE_BYTES = 1_048_576
MAX_YEARS = 200
COMPONENT = "paperless-bridge-jobs"


class TableError(ValueError):
    """The table cannot be used; the message names the problem, never a value."""

    reason = "bad_retention_table"


def field_name(environ: dict | None = None) -> str:
    value = (os.environ if environ is None else environ).get(FIELD_ENV, "").strip()
    return value or DEFAULT_FIELD


def table_path(environ: dict | None = None) -> Path:
    value = (os.environ if environ is None else environ).get(TABLE_ENV, "").strip()
    return Path(value or TABLE_PATH)


def _unique_loader():
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        keys = []
        for key_node, _value in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in keys:
                raise TableError("a key is given twice")
            keys.append(key)
        return loader.construct_mapping(node, deep=deep)

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return Loader


def parse_table(text: str) -> dict[int, int]:
    """document type id -> years, from the YAML text. Empty table -> {}."""
    import yaml

    try:
        data = yaml.load(text, Loader=_unique_loader())
    except yaml.YAMLError:
        raise TableError("not YAML") from None
    if data is None:
        return {}
    if not isinstance(data, dict) or not set(data) <= {"document_types"}:
        raise TableError("only the key document_types is allowed")
    entries = data.get("document_types")
    if entries is None:
        return {}
    if not isinstance(entries, dict):
        raise TableError("document_types is not a mapping")
    table: dict[int, int] = {}
    for key, years in entries.items():
        type_id = key if isinstance(key, int) and not isinstance(key, bool) else (
            int(key) if isinstance(key, str) and key.isascii() and key.isdigit() else None)
        if type_id is None or type_id < 1:
            raise TableError("a key is not a document type id")
        if type_id in table:
            raise TableError(f"document type {type_id} is given twice")
        if isinstance(years, bool) or not isinstance(years, int) \
                or not 1 <= years <= MAX_YEARS:
            raise TableError(f"the period of document type {type_id} is not a whole number "
                             f"of years from 1 to {MAX_YEARS}")
        table[type_id] = years
    return table


def load_table(path: Path | None = None) -> dict[int, int]:
    """The table at `path`; a missing file is an empty table (no retention filled)."""
    path = path or table_path()
    try:
        with path.open("rb") as fh:
            raw = fh.read(MAX_TABLE_BYTES + 1)
    except FileNotFoundError:
        return {}
    except OSError:
        raise TableError(f"{path} is unreadable") from None
    if len(raw) > MAX_TABLE_BYTES:
        raise TableError(f"{path} is too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise TableError(f"{path} is not UTF-8") from None
    try:
        return parse_table(text)
    except TableError as exc:
        raise TableError(f"{path}: {exc}") from None


def until(created: _dt.date, years: int) -> _dt.date:
    """The end of the retention period: 31 December of the creation year plus `years`."""
    return _dt.date(created.year + years, 12, 31)


def ensure_field(environ: dict | None = None):
    """The date field, created when missing; refuses a field of that name of another type."""
    from documents.models import CustomField

    name = field_name(environ)
    found = CustomField.objects.filter(name__iexact=name)
    if found.count() > 1:
        raise TableError(f"{FIELD_ENV}: more than one custom field has this name")
    field = found.first()
    if field is None:
        field = CustomField.objects.create(name=name, data_type="date")
    elif field.data_type != "date":
        raise TableError(f"{FIELD_ENV}: the custom field exists and is not a date field")
    return field


def ensure_field_task(environ: dict | None = None) -> dict:
    """The jobs' start task: the field exists and the table can be read."""
    table = load_table(table_path(environ))
    field = ensure_field(environ)
    return {"field": field.pk, "document_types": len(table)}


def dates_for(document_ids) -> dict[int, _dt.date]:
    """document id -> retention date, for the documents of `document_ids` that have one."""
    from documents.models import CustomField, CustomFieldInstance

    field = CustomField.objects.filter(name__iexact=field_name(), data_type="date").first()
    if field is None:
        return {}
    rows = CustomFieldInstance.global_objects.filter(
        field=field, document_id__in=list(document_ids), value_date__isnull=False,
    ).values_list("document_id", "value_date")
    return dict(rows)


def future(dates: dict[int, _dt.date], today: _dt.date | None = None) -> dict[int, _dt.date]:
    today = today or _dt.datetime.now(_dt.UTC).date()
    return {doc: when for doc, when in dates.items() if when > today}


def _fill(field, table: dict[int, int], documents) -> list[int]:
    """Create the date of each of `documents` ((id, type id, created)) that has none."""
    from documents.models import CustomFieldInstance

    rows = [CustomFieldInstance(field=field, document_id=pk,
                                value_date=until(_as_date(created), table[type_id]))
            for pk, type_id, created in documents if type_id in table and created]
    # A document that has the field (also empty, also in the trash) keeps what it has.
    having = set(CustomFieldInstance.global_objects.filter(
        field=field, document_id__in=[row.document_id for row in rows]).values_list(
        "document_id", flat=True))
    rows = [row for row in rows if row.document_id not in having]
    CustomFieldInstance.objects.bulk_create(rows, batch_size=500)
    return [row.document_id for row in rows]


def apply(environ: dict | None = None) -> dict:
    """The repair pass: fill the date of every document of a listed type without one."""
    from django.db import transaction
    from documents.models import Document

    table = load_table(table_path(environ))
    if not table:
        return {"document_types": 0, "set": 0}
    with transaction.atomic():
        field = ensure_field(environ)
        # Documents in the trash count too: they come back with their date.
        missing = Document.global_objects.filter(document_type_id__in=list(table)).exclude(
            custom_fields__field=field).values_list("pk", "document_type_id", "created")
        filled = _fill(field, table, missing)
    from . import paperless

    paperless.reindex(filled, COMPONENT)
    return {"document_types": len(table), "set": len(filled)}


def fill_one(document_id: int, environ: dict | None = None) -> bool:
    """Filing: the date of one new document; True when one was set."""
    from django.db import transaction
    from documents.models import Document

    table = load_table(table_path(environ))
    if not table:
        return False
    with transaction.atomic():
        field = ensure_field(environ)
        found = Document.global_objects.filter(pk=document_id).values_list(
            "pk", "document_type_id", "created")
        filled = _fill(field, table, found)
    if filled:
        from . import paperless

        paperless.reindex(filled, "paperless-post-consume")
    return bool(filled)


def post_consume_main(environ: dict | None = None) -> int:
    """Paperless' post-consume script (bridge/post-consume). Always exit 0: the document
    is stored already, and a date it could not set is set by the repair pass."""
    from . import log

    env = os.environ if environ is None else environ
    try:
        if not load_table(table_path(env)):
            return 0
        document_id = int(env.get("DOCUMENT_ID", ""))
        from . import paperless

        paperless.setup()
        filled = fill_one(document_id, env)
        log.emit("paperless-post-consume", "retention_filed", set=int(filled))
    except Exception as exc:  # noqa: BLE001 - never fail the consumption
        log.emit("paperless-post-consume", "retention_not_filed", error=type(exc).__name__,
                 reason=str(exc)[:200] if isinstance(exc, TableError) else "")
    return 0


def _as_date(value) -> _dt.date:
    return value.date() if isinstance(value, _dt.datetime) else value


if __name__ == "__main__":
    sys.exit(post_consume_main())
