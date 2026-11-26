"""Student applications to topics and professor review workflow."""
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import ApiError
from ..models import (
    Application,
    ApplicationStatus,
    ClosureReason,
    Topic,
    TopicStatus,
    User,
    UserRole,
    utc_now,
)
from ..schemas import ApplicationCreate, ApplicationOut, ApplicationReview
from ..security import professor_or_admin, student_only
from ..serializers import application_to_out

router = APIRouter(prefix="/api/applications", tags=["applications"])

MAX_PENDING_APPLICATIONS = 3


def student_has_assigned_topic(db: Session, student_id: int) -> bool:
    return bool(
        db.scalar(
            select(func.count(Application.id)).where(
                Application.student_id == student_id, Application.status == ApplicationStatus.ACCEPTED
            )
        )
    )


def get_application(db: Session, application_id: int) -> Application:
    application = db.get(Application, application_id)
    if application is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "application_not_found", "Application not found.")
    return application


@router.post("", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def apply_to_topic(payload: ApplicationCreate, db: Session = Depends(get_db), student: User = Depends(student_only)):
    topic = db.get(Topic, payload.topic_id)
    if topic is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "topic_not_found", "Topic not found.")
    if topic.status != TopicStatus.AVAILABLE:
        raise ApiError(status.HTTP_409_CONFLICT, "topic_unavailable", "This topic is no longer available: it was taken or closed.")
    if student_has_assigned_topic(db, student.id):
        raise ApiError(status.HTTP_409_CONFLICT, "student_already_assigned", "You already have an assigned thesis topic.")

    pending_count = db.scalar(
        select(func.count(Application.id)).where(
            Application.student_id == student.id, Application.status == ApplicationStatus.PENDING
        )
    )
    if pending_count >= MAX_PENDING_APPLICATIONS:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "pending_limit_reached",
            f"You can only have {MAX_PENDING_APPLICATIONS} pending applications at a time.",
            limit=MAX_PENDING_APPLICATIONS,
        )

    existing = db.scalar(
        select(Application).where(Application.topic_id == topic.id, Application.student_id == student.id)
    )
    if existing and existing.status != ApplicationStatus.WITHDRAWN:
        raise ApiError(status.HTTP_409_CONFLICT, "already_applied", "You already applied to this topic.")

    if existing:  # re-applying after withdrawing
        application = existing
        application.status = ApplicationStatus.PENDING
        application.motivation = payload.motivation.strip()
        application.feedback = ""
        application.closure_reason = None
        application.created_at = utc_now()
        application.reviewed_at = None
    else:
        application = Application(topic_id=topic.id, student_id=student.id, motivation=payload.motivation.strip())
        db.add(application)
    db.commit()
    db.refresh(application)
    return application_to_out(application)


@router.get("/mine", response_model=list[ApplicationOut])
def list_my_applications(db: Session = Depends(get_db), student: User = Depends(student_only)):
    query = select(Application).where(Application.student_id == student.id).order_by(Application.created_at.desc())
    return [application_to_out(a) for a in db.scalars(query)]


@router.post("/{application_id}/withdraw", response_model=ApplicationOut)
def withdraw_application(application_id: int, db: Session = Depends(get_db), student: User = Depends(student_only)):
    application = get_application(db, application_id)
    if application.student_id != student.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "application_not_found", "Application not found.")
    if application.status != ApplicationStatus.PENDING:
        raise ApiError(status.HTTP_409_CONFLICT, "only_pending_withdrawable", "Only pending applications can be withdrawn.")
    application.status = ApplicationStatus.WITHDRAWN
    db.commit()
    db.refresh(application)
    return application_to_out(application)


@router.get("/received", response_model=list[ApplicationOut])
def list_received_applications(
    application_status: ApplicationStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(professor_or_admin),
):
    query = select(Application).join(Topic).order_by(Application.created_at.desc())
    if user.role != UserRole.ADMIN:
        query = query.where(Topic.professor_id == user.id)
    if application_status:
        query = query.where(Application.status == application_status)
    return [application_to_out(a) for a in db.scalars(query)]


@router.post("/{application_id}/review", response_model=ApplicationOut)
def review_application(
    application_id: int,
    payload: ApplicationReview,
    db: Session = Depends(get_db),
    user: User = Depends(professor_or_admin),
):
    application = get_application(db, application_id)
    # Lock the topic row (PostgreSQL) so two simultaneous acceptances can't exceed its seats.
    topic = db.get(Topic, application.topic_id, with_for_update=True)
    if user.role != UserRole.ADMIN and topic.professor_id != user.id:
        raise ApiError(status.HTTP_403_FORBIDDEN, "application_not_owner", "Only the topic's professor can review this application.")
    if application.status != ApplicationStatus.PENDING:
        raise ApiError(status.HTTP_409_CONFLICT, "application_already_reviewed", "This application was already reviewed.")

    now = utc_now()
    application.feedback = payload.feedback.strip()
    application.reviewed_at = now

    if payload.decision == ApplicationStatus.REJECTED:
        application.status = ApplicationStatus.REJECTED
        db.commit()
        db.refresh(application)
        return application_to_out(application)

    # --- Acceptance: enforce "one topic per student" and "no over-assignment" ---
    if topic.status != TopicStatus.AVAILABLE or topic.accepted_count >= topic.max_students:
        raise ApiError(status.HTTP_409_CONFLICT, "no_seats_left", "The topic has no seats left.")
    if student_has_assigned_topic(db, application.student_id):
        raise ApiError(status.HTTP_409_CONFLICT, "student_assigned_elsewhere", "The student was already accepted on another topic.")

    application.status = ApplicationStatus.ACCEPTED

    # The student is now assigned: withdraw their other pending applications.
    other_pending = db.scalars(
        select(Application).where(
            Application.student_id == application.student_id,
            Application.status == ApplicationStatus.PENDING,
            Application.id != application.id,
        )
    )
    for other in other_pending:
        other.status = ApplicationStatus.WITHDRAWN
        other.closure_reason = ClosureReason.ACCEPTED_ELSEWHERE
        other.reviewed_at = now

    db.flush()
    db.refresh(topic)
    if topic.accepted_count >= topic.max_students:
        topic.status = TopicStatus.ASSIGNED
        for other in topic.applications:
            if other.status == ApplicationStatus.PENDING:
                other.status = ApplicationStatus.REJECTED
                other.closure_reason = ClosureReason.SEATS_FILLED
                other.reviewed_at = now

    db.commit()
    db.refresh(application)
    return application_to_out(application)
