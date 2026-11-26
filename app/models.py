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


class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    research_line: Mapped[str] = mapped_column(String(120))
    program: Mapped[str] = mapped_column(String(120))
    keywords: Mapped[str] = mapped_column(String(255), default="")
    max_students: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[TopicStatus] = mapped_column(Enum(TopicStatus), default=TopicStatus.AVAILABLE)
    professor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    professor: Mapped[User] = relationship(back_populates="topics")
    applications: Mapped[list["Application"]] = relationship(
        back_populates="topic", cascade="all, delete-orphan"
    )

    @property
    def accepted_count(self) -> int:
        return sum(1 for app in self.applications if app.status == ApplicationStatus.ACCEPTED)

    @property
    def pending_count(self) -> int:
        return sum(1 for app in self.applications if app.status == ApplicationStatus.PENDING)


class Application(Base):
    """A student's application to a topic. Once accepted it becomes the
    student-advisor relationship that milestones hang from."""

    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("topic_id", "student_id", name="uq_topic_student"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"))
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    motivation: Mapped[str] = mapped_column(Text)
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus), default=ApplicationStatus.PENDING
    )
    feedback: Mapped[str] = mapped_column(Text, default="")
    closure_reason: Mapped[ClosureReason | None] = mapped_column(
        Enum(ClosureReason, native_enum=False, length=32), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    topic: Mapped[Topic] = relationship(back_populates="applications")
    student: Mapped[User] = relationship(back_populates="applications")
    milestones: Mapped[list["Milestone"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="Milestone.due_date"
    )


class Milestone(Base):
    """Progress milestone agreed between a student and their advisor."""

    __tablename__ = "milestones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[MilestoneStatus] = mapped_column(
        Enum(MilestoneStatus), default=MilestoneStatus.PENDING
    )
    submission_text: Mapped[str] = mapped_column(Text, default="")
    submission_url: Mapped[str] = mapped_column(String(500), default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    advisor_feedback: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    application: Mapped[Application] = relationship(back_populates="milestones")

    @property
    def is_overdue(self) -> bool:
        """Past its due date while still waiting for the student."""
        waiting_for_student = self.status in (MilestoneStatus.PENDING, MilestoneStatus.NEEDS_CHANGES)
        return waiting_for_student and self.due_date < today()
