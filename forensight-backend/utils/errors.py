from typing import Any, Optional


class ApiError(Exception):
    """Raise anywhere in a request; app.py turns it into the standard JSON error."""

    def __init__(self, code: str, message: str, status: int = 400, details: Optional[Any] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details
