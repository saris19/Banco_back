"""Milestone tracking between a student and their advisor.

Once a professor accepts an application, that professor becomes the
student's advisor and the application becomes a *thesis track*:

1. The advisor defines milestones with a due date (proposal, progress reports, final document...).
2. The student submits each milestone (summary + optional link to the document).
3. The advisor approves it or asks for changes with feedback; the student can resubmit.
4. Progress (% approved) and overdue milestones are visible to the student,
   the advisor and the program coordination.
"""
from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import UNPROCESSABLE_CONTENT, ApiError
from ..models import (
    Application,
    ApplicationStatus,
    Milestone,
    MilestoneStatus,
    Topic,
    User,
    UserRole,
    today,
    utc_now,
)
from ..schemas import (
    MilestoneCreate,
    MilestoneOut,
    MilestoneReview,
    MilestoneSubmit,
    MilestoneUpdate,
    ThesisTrackOut,
)
from ..security import get_current_user, professor_or_admin, student_only
from ..serializers import milestone_to_out, thesis_track_to_out

router = APIRouter(prefix="/api/milestones", tags=["milestones"])


# ---------- Access helpers ----------


def is_advisor(user: User, application: Application) -> bool:
    return user.role == UserRole.ADMIN or application.topic.professor_id == user.id


def get_track(db: Session, application_id: int, user: User) -> Application:
    """An accepted application the user can see (its student, its advisor or an admin)."""
    application = db.get(Application, application_id)
    if application is None or application.status != ApplicationStatus.ACCEPTED:
        raise ApiError(status.HTTP_404_NOT_FOUND, "track_not_found", "No thesis in progress with that id.")
    if not (is_advisor(user, application) or application.student_id == user.id):
        raise ApiError(status.HTTP_403_FORBIDDEN, "forbidden", "You are not allowed to perform this action.")
    return application


def get_milestone(db: Session, milestone_id: int) -> Milestone:
    milestone = db.get(Milestone, milestone_id)
    if milestone is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "milestone_not_found", "Milestone not found.")
    return milestone


def get_milestone_as_advisor(db: Session, milestone_id: int, user: User) -> Milestone:
    milestone = get_milestone(db, milestone_id)
    if not is_advisor(user, milestone.application):
        raise ApiError(status.HTTP_403_FORBIDDEN, "milestone_not_advisor", "Only the student's advisor can manage this milestone.")
    return milestone


def ensure_not_past(due_date) -> None:
    if due_date < today():
        raise ApiError(UNPROCESSABLE_CONTENT, "due_date_in_past", "The due date cannot be in the past.")


# ---------- Thesis tracks ----------


@router.get("/tracks", response_model=list[ThesisTrackOut])
def list_tracks(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Students see their own thesis, professors their advisees, admins every thesis in progress."""
    query = (
        select(Application)
        .join(Topic)
        .where(Application.status == ApplicationStatus.ACCEPTED)
        .order_by(Application.reviewed_at.desc())
    )
    if user.role == UserRole.STUDENT:
        query = query.where(Application.student_id == user.id)
    elif user.role == UserRole.PROFESSOR:
        query = query.where(Topic.professor_id == user.id)
    return [thesis_track_to_out(application) for application in db.scalars(query)]


@router.get("/tracks/{application_id}", response_model=ThesisTrackOut)
def get_track_detail(application_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return thesis_track_to_out(get_track(db, application_id, user))


# ---------- Advisor: define milestones ----------


@router.post("", response_model=MilestoneOut, status_code=status.HTTP_201_CREATED)
def create_milestone(payload: MilestoneCreate, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)):
    application = get_track(db, payload.application_id, user)
    if not is_advisor(user, application):
        raise ApiError(status.HTTP_403_FORBIDDEN, "milestone_not_advisor", "Only the student's advisor can manage this milestone.")
    ensure_not_past(payload.due_date)
    milestone = Milestone(
        application_id=application.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        due_date=payload.due_date,
    )
    db.add(milestone)
    db.commit()
    db.refresh(milestone)
    return milestone_to_out(milestone)


@router.put("/{milestone_id}", response_model=MilestoneOut)
def update_milestone(
    milestone_id: int, payload: MilestoneUpdate, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)
):
    milestone = get_milestone_as_advisor(db, milestone_id, user)
    if milestone.status == MilestoneStatus.APPROVED:
        raise ApiError(status.HTTP_409_CONFLICT, "milestone_locked", "Approved milestones cannot be changed.")
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    if "due_date" in changes and changes["due_date"] != milestone.due_date:
        ensure_not_past(changes["due_date"])
    for field, value in changes.items():
        setattr(milestone, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    db.refresh(milestone)
    return milestone_to_out(milestone)


@router.delete("/{milestone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_milestone(milestone_id: int, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)):
    milestone = get_milestone_as_advisor(db, milestone_id, user)
    if milestone.status != MilestoneStatus.PENDING:
        raise ApiError(status.HTTP_409_CONFLICT, "milestone_locked", "Only milestones without deliveries can be deleted.")
    db.delete(milestone)
    db.commit()


# ---------- Student: submit ----------


@router.post("/{milestone_id}/submit", response_model=MilestoneOut)
def submit_milestone(
    milestone_id: int, payload: MilestoneSubmit, db: Session = Depends(get_db), student: User = Depends(student_only)
):
    milestone = get_milestone(db, milestone_id)
    if milestone.application.student_id != student.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "milestone_not_found", "Milestone not found.")
    if milestone.status not in (MilestoneStatus.PENDING, MilestoneStatus.NEEDS_CHANGES):
        raise ApiError(status.HTTP_409_CONFLICT, "milestone_not_submittable", "This milestone is not waiting for a delivery.")
    milestone.submission_text = payload.submission_text.strip()
    milestone.submission_url = payload.submission_url.strip()
    milestone.submitted_at = utc_now()
    milestone.status = MilestoneStatus.SUBMITTED
    db.commit()
    db.refresh(milestone)
    return milestone_to_out(milestone)


# ---------- Advisor: review ----------


@router.post("/{milestone_id}/review", response_model=MilestoneOut)
def review_milestone(
    milestone_id: int, payload: MilestoneReview, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)
):
    milestone = get_milestone_as_advisor(db, milestone_id, user)
    if milestone.status != MilestoneStatus.SUBMITTED:
        raise ApiError(status.HTTP_409_CONFLICT, "milestone_not_reviewable", "Only submitted milestones can be reviewed.")
    if payload.decision == MilestoneStatus.NEEDS_CHANGES and not payload.feedback.strip():
        raise ApiError(
            UNPROCESSABLE_CONTENT,
            "feedback_required",
            "Explain what the student must change.",
        )
    milestone.status = payload.decision
    milestone.advisor_feedback = payload.feedback.strip()
    milestone.reviewed_at = utc_now()
    db.commit()
    db.refresh(milestone)
    return milestone_to_out(milestone)
