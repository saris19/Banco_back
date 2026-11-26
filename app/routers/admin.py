"""Administration endpoints: statistics, progress report and professor account management."""
from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Application, ApplicationStatus, Milestone, Topic, TopicStatus, User, UserRole
from ..schemas import ProfessorCreate, UserOut
from ..security import admin_only, get_current_user
from ..serializers import progress_of
from .auth import create_user

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/stats")
def get_stats(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Bank-wide indicators (visible to every role on the home dashboard)."""

    def count_topics(topic_status: TopicStatus) -> int:
        return db.scalar(select(func.count(Topic.id)).where(Topic.status == topic_status)) or 0

    def count_applications(application_status: ApplicationStatus) -> int:
        return db.scalar(select(func.count(Application.id)).where(Application.status == application_status)) or 0

    by_line = db.execute(
        select(Topic.research_line, func.count(Topic.id))
        .where(Topic.status != TopicStatus.CLOSED)
        .group_by(Topic.research_line)
        .order_by(func.count(Topic.id).desc())
    ).all()

    active_milestones = db.scalars(
        select(Milestone).join(Application).where(Application.status == ApplicationStatus.ACCEPTED)
    ).all()
    milestone_progress = progress_of(list(active_milestones))

    return {
        "topics": {
            "available": count_topics(TopicStatus.AVAILABLE),
            "assigned": count_topics(TopicStatus.ASSIGNED),
            "closed": count_topics(TopicStatus.CLOSED),
        },
        "applications": {
            "pending": count_applications(ApplicationStatus.PENDING),
            "accepted": count_applications(ApplicationStatus.ACCEPTED),
            "rejected": count_applications(ApplicationStatus.REJECTED),
        },
        "milestones": milestone_progress.model_dump(),
        "professors": db.scalar(select(func.count(User.id)).where(User.role == UserRole.PROFESSOR)) or 0,
        "students": db.scalar(select(func.count(User.id)).where(User.role == UserRole.STUDENT)) or 0,
        "topics_by_research_line": [{"research_line": line, "count": count} for line, count in by_line],
    }


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return db.scalars(select(User).order_by(User.role, User.full_name)).all()


@router.post("/professors", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_professor(payload: ProfessorCreate, db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return create_user(db, payload, UserRole.PROFESSOR)
