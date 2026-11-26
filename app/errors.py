"""Typed API errors.

Every error the API raises carries a stable machine-readable ``code`` plus an
English ``message``. The frontend translates the code into the interface
language, so no user-facing copy lives in the backend.
"""
from typing import Any

from fastapi import HTTPException


class ApiError(HTTPException):
    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(status_code, {"code": code, "message": message, **extra})
        self.code = code

# Starlette renamed this constant across versions; the number is stable.
UNPROCESSABLE_CONTENT = 422
