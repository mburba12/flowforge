"""Values that belong to the current request (each request runs in its own context)."""

from contextvars import ContextVar

# The reason a person gave for a change (X-Change-Reason header, or the electronic
# signature that authorized it); stored with every record-history entry of the request.
change_reason: ContextVar[str] = ContextVar("ff_change_reason", default="")
