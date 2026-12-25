"""Errors translated to the public TraceRAG error response by the app."""

from contracts.models import ErrorCode


class ApiError(Exception):
    def __init__(self, status: int, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
