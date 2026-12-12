"""Paperless' Django, started in a bridge process that runs in the Paperless image.

The jobs and the actions use Paperless' own models (Django ORM) with the settings the
web server has (the same environment), so no administrator key or API token sits in an
integration layer. Only this module knows where Paperless keeps its sources.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SRC_DIR = Path(os.environ.get("PAPERLESS_SRC_DIR", "/usr/src/paperless/src"))

_ready = False


# Settings of the web service (from the add-on's .env) the bridge services get too,
# because what they run depends on them: the search index (reindex after an erase, a
# restore, a retention date), the classifier (post-restore), file names, the history.
OPTIONAL_SETTINGS = (
    "PAPERLESS_SEARCH_LANGUAGE", "PAPERLESS_AUDIT_LOG_ENABLED", "PAPERLESS_FILENAME_FORMAT",
    "PAPERLESS_FILENAME_FORMAT_REMOVE_NONE", "PAPERLESS_CLASSIFIER_MATCH_THRESHOLD",
)


def setup() -> None:
    """Import Paperless' settings and start Django once."""
    global _ready
    if _ready:
        return
    if not (SRC_DIR / "manage.py").is_file():
        raise RuntimeError(f"Paperless sources not found at {SRC_DIR}; run in the Paperless image")
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))
    # Compose passes these as empty when the .env leaves them out; Paperless reads an
    # empty value as set (an empty file name format, an invalid language), so unset them.
    for name in OPTIONAL_SETTINGS:
        if os.environ.get(name, None) == "":
            del os.environ[name]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "paperless.settings")
    import django

    django.setup()
    _ready = True


def version() -> str:
    """The Paperless-ngx version, e.g. `3.5.1`."""
    setup()
    from paperless.version import __full_version_str__

    return str(__full_version_str__)


def manage(*args: str) -> int:
    """Run one Paperless management command in this process; its exit status."""
    setup()
    from django.core.management import call_command

    try:
        call_command(*args)
    except SystemExit as exc:  # a command that exits on its own
        return int(exc.code or 0)
    return 0


def all_objects(model):
    """Every row of `model`, also those in Paperless' trash (soft delete)."""
    return getattr(model, "global_objects", model.objects)


def reindex(document_ids, component: str) -> None:
    """Rewrite the search index entries of these documents after a change made past
    Paperless' own signals. A failure is logged with its count; the change stands, and
    `document_index reindex` rebuilds the index."""
    ids = sorted(set(document_ids))
    if not ids:
        return
    from . import log

    try:
        from documents.search import get_backend

        with get_backend().batch_update() as batch:
            batch.add_or_update_ids(ids)
    except Exception as exc:  # noqa: BLE001 - report the gap, keep the change
        log.emit(component, "reindex_failed", documents=len(ids), error=type(exc).__name__)
