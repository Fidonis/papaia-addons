"""The Paperless workflow that calls the relay: action `events-setup`.

`papaia-ctl addon run paperless events-setup` creates or updates one Paperless
workflow, named WORKFLOW_NAME: trigger "document added", action "webhook" to the relay
(paperless-bridge) with the token of PAPERLESS_EVENTS_TOKEN, the document's id and when it was added.
Running it again repairs the workflow to exactly this state; any other workflow is left
alone. `events-setup remove` deletes it (and its trigger and action).
"""

from __future__ import annotations

import os
import sys

WORKFLOW_NAME = "papaia: document.added"
RELAY_URL = "http://paperless-bridge:8080/paperless/document-added"
TOKEN_HEADER = "X-Papaia-Bridge-Token"
# `added` makes the event id unique across restores (relay.py).
PARAMS = {"doc_id": "{{ doc_id }}", "added": "{{ added }}"}
# Paperless' choices (documents/models.py of Paperless-ngx 3.5.1).
TRIGGER_DOCUMENT_ADDED = 2
ACTION_WEBHOOK = 4


def token(environ: dict | None = None) -> str:
    value = (os.environ if environ is None else environ).get("PAPERLESS_EVENTS_TOKEN", "")
    if len(value) < 32 or value.startswith("GENERATE_"):
        raise ValueError("PAPERLESS_EVENTS_TOKEN must be set, at least 32 characters")
    return value


def webhook_fields(secret: str) -> dict:
    return {
        "url": RELAY_URL,
        "use_params": True,
        "as_json": True,
        "params": dict(PARAMS),
        "body": None,
        "headers": {TOKEN_HEADER: secret},
        "include_document": False,
    }


def ensure(secret: str) -> dict:
    """Create or repair the workflow; {"workflow": id, "changed": bool}."""
    from django.db import transaction
    from documents.models import (
        Workflow,
        WorkflowAction,
        WorkflowActionWebhook,
        WorkflowTrigger,
    )

    with transaction.atomic():
        workflow, created = Workflow.objects.get_or_create(
            name=WORKFLOW_NAME, defaults={"order": 0, "enabled": True})
        changed = created or not workflow.enabled
        workflow.enabled = True
        workflow.save()
        triggers = list(workflow.triggers.all())
        if len(triggers) != 1 or triggers[0].type != TRIGGER_DOCUMENT_ADDED:
            for trigger in triggers:
                workflow.triggers.remove(trigger)
                trigger.delete()
            workflow.triggers.add(WorkflowTrigger.objects.create(type=TRIGGER_DOCUMENT_ADDED))
            changed = True
        actions = list(workflow.actions.all())
        fields = webhook_fields(secret)
        if len(actions) == 1 and actions[0].type == ACTION_WEBHOOK and actions[0].webhook:
            hook = actions[0].webhook
            for key, value in fields.items():
                if getattr(hook, key) != value:
                    setattr(hook, key, value)
                    changed = True
            hook.save()
        else:
            for action in actions:
                workflow.actions.remove(action)
                action.delete()
            hook = WorkflowActionWebhook.objects.create(**fields)
            workflow.actions.add(WorkflowAction.objects.create(type=ACTION_WEBHOOK, webhook=hook))
            changed = True
    return {"workflow": workflow.pk, "changed": changed}


def remove() -> dict:
    from django.db import transaction
    from documents.models import Workflow

    with transaction.atomic():
        found = Workflow.objects.filter(name=WORKFLOW_NAME).first()
        if found is None:
            return {"removed": 0}
        for trigger in found.triggers.all():
            trigger.delete()
        for action in found.actions.all():
            if action.webhook:
                action.webhook.delete()
            action.delete()
        found.delete()
    return {"removed": 1}


def main(argv: list[str]) -> int:
    from . import log, paperless

    paperless.setup()
    if argv[:1] == ["remove"]:
        result = remove()
        operation = "events.workflow.remove"
    else:
        try:
            secret = token()
        except ValueError as exc:
            print(f"events-setup: {exc}", file=sys.stderr)
            return 2
        result = ensure(secret)
        operation = "events.workflow.ensure"
    log.audit("paperless-bridge-actions", operation,
              object_ref={"type": "workflow", "id": WORKFLOW_NAME}, detail=result)
    print(f"events-setup: {result}")
    return 0
