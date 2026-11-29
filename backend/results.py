"""Structured result states used by every backend operation."""
STATES = ("success", "partial", "failed", "cancelled", "unsupported", "needs_admin")


def result(status: str, message: str = "", **data):
    if status not in STATES:
        raise ValueError(f"invalid result status: {status}")
    return {"status": status, "message": message, **data}


class ActionError(Exception):
    """Raised by actions to signal a non-success state with a clear message."""

    def __init__(self, status: str, message: str, **data):
        super().__init__(message)
        if status not in STATES:
            raise ValueError(status)
        self.status = status
        self.data = data
