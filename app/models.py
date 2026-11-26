"""ORM models for the thesis project bank."""
import enum
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .config import DEFAULT_PROGRAM
from .database import Base


class UserRole(str, enum.Enum):
    STUDENT = "student"
    PROFESSOR = "professor"
    ADMIN = "admin"


class TopicStatus(str, enum.Enum):
    AVAILABLE = "available"   # open for applications
    ASSIGNED = "assigned"     # all seats taken
    CLOSED = "closed"         # withdrawn by the professor


class ApplicationStatus(str, enum.Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class ClosureReason(str, enum.Enum):
    """Why the system (not a person) closed an application."""

    ACCEPTED_ELSEWHERE = "accepted_elsewhere"  # student got another topic
    SEATS_FILLED = "seats_filled"              # topic ran out of seats
    TOPIC_CLOSED = "topic_closed"              # professor withdrew the topic


class MilestoneStatus(str, enum.Enum):
    PENDING = "pending"               # waiting for the student's delivery
    SUBMITTED = "submitted"           # delivered, waiting for the advisor
    APPROVED = "approved"             # accepted by the advisor
    NEEDS_CHANGES = "needs_changes"   # advisor asked for a new delivery


def utc_now() -> datetime:
    """Naive UTC timestamp (SQLite stores datetimes without timezone)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def today() -> date:
    return utc_now().date()


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.STUDENT)
    program: Mapped[str] = mapped_column(String(120), default=DEFAULT_PROGRAM)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    topics: Mapped[list["Topic"]] = relationship(back_populates="professor")
    applications: Mapped[list["Application"]] = relationship(back_populates="student")
