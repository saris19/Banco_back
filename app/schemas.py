"""Pydantic request/response schemas."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .config import DEFAULT_PROGRAM
from .models import ApplicationStatus, ClosureReason, MilestoneStatus, TopicStatus, UserRole

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


# ---------- Users ----------


class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=3, max_length=120)
    email: str = Field(pattern=EMAIL_PATTERN, max_length=120)
    password: str = Field(min_length=6, max_length=128)
    program: str = Field(default=DEFAULT_PROGRAM, max_length=120)


class ProfessorCreate(RegisterRequest):
    """Same fields as a student registration; only an admin can submit it."""


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: UserRole
    program: str
