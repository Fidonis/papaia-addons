"""Log lines and audit rows of the bridge.

Messages go to standard error as one JSON object per line. They name what happened with
ids, counts and reason codes; never a title, a person's name, a note, a file name or a
value of a document. Writes that change Paperless print one `papaia.audit/1` row on
standard error as well (the add-on's other writer, paperless-gate, does the same), never
the changed values.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
import uuid

_CORRELATION = re.compile(r"\A[A-Za-z0-9-]{1,64}\Z")


def now_iso() -> str:
    """UTC with milliseconds and `Z`, the form papaia.audit/1 uses."""
    moment = _dt.datetime.now(_dt.UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def correlation_id(value: str | None = None) -> str:
    """`value` (or PAPAIA_CORRELATION_ID) when it has the papaia.audit/1 form, else new."""
    candidate = value if value is not None else os.environ.get("PAPAIA_CORRELATION_ID", "")
    if candidate and _CORRELATION.match(candidate):
        return candidate
    return uuid.uuid4().hex


def emit(component: str, event: str, **fields: object) -> None:
    """One log line on standard error."""
    record = {"time": now_iso(), "component": component, "event": event}
    record.update(fields)
    print(json.dumps(record, ensure_ascii=True, sort_keys=True), file=sys.stderr, flush=True)


def audit(
    writer: str,
    operation: str,
    *,
    effect: str = "write",
    result: str = "allowed",
    event: str = "config_changed",
    object_ref: dict | None = None,
    correlation: str | None = None,
    detail: dict | None = None,
    stream=None,
) -> dict:
    """One papaia.audit/1 row (standard error unless `stream` is given); returned too."""
    row = {
        "format": "papaia.audit/1",
        "time": now_iso(),
        "correlation_id": correlation_id(correlation),
        "writer": f"paperless/{writer}",
        "role": "server",
        "sub": None,
        "identity_kind": None,
        "operation": operation,
        "effect": effect,
        "result": result,
        "event": event,
        "object_ref": object_ref,
    }
    if detail is not None:
        row["detail"] = detail
    print(json.dumps(row, ensure_ascii=True), file=stream or sys.stderr, flush=True)
    return row
