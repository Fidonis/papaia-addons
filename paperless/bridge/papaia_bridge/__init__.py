"""paperless-bridge: the papaia-specific parts of the paperless add-on.

Paperless-ngx and paperless-mcp-rbac stay generic; what only the platform needs lives
here, in one package:

- the jobs (`jobs.py`), run in the Paperless image next to Paperless: start-up
  bootstrap and scheduled tasks;
- the operator and lifecycle actions (`actions.py`), run in the Paperless image with
  `docker compose run --rm`;
- the signing event relay (`relay.py`), standard library only, run in the bridge's own
  minimal image.

Modules that use Django import it only inside functions, so the pure parts (parsing,
signing, receipts, the journal format) are tested without Paperless.

Logs never carry content: no title, name of a person, note, file name or value of a
document, only ids, counts and reason codes.
"""

__all__ = ["__version__"]

__version__ = "0.1.0"
