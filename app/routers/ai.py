"""AI assistant endpoints (Claude API). See app/ai_assistant.py for the prompts."""
from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import ai_assistant, config
from ..database import get_db
from ..errors import ApiError
from ..models import MilestoneStatus, Topic, TopicStatus, User, today
from ..schemas import (
    AiStatus,
    FeedbackDraft,
    MilestonePlanSuggestion,
    RecommendationRequest,
    SuggestedMilestone,
    TopicRecommendation,
)
from ..security import get_current_user, professor_or_admin, student_only
from .applications import student_has_assigned_topic
from .milestones import get_milestone_as_advisor, get_track, is_advisor
from .topics import to_topic_context

router = APIRouter(prefix="/api/ai", tags=["ai"])


def call_assistant(function, *args, **kwargs):
    """Runs an assistant function and maps its failures to API errors."""
    if not ai_assistant.is_enabled():
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "ai_disabled", "The AI assistant is not configured.")
    try:
        return function(*args, **kwargs)
    except ai_assistant.AiUnavailableError as error:
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "ai_unavailable", str(error)) from error


@router.get("/status", response_model=AiStatus)
def get_status(_: User = Depends(get_current_user)):
    enabled = ai_assistant.is_enabled()
    return AiStatus(enabled=enabled, model=config.AI_MODEL if enabled else None)


@router.post("/recommendations", response_model=list[TopicRecommendation])
def recommend_topics(payload: RecommendationRequest, db: Session = Depends(get_db), student: User = Depends(student_only)):
    """Ranks the available topics against what the student says they like and know."""
    if student_has_assigned_topic(db, student.id):
        raise ApiError(status.HTTP_409_CONFLICT, "student_already_assigned", "You already have an assigned thesis topic.")
    topics = {
        topic.id: topic
        for topic in db.scalars(
            select(Topic).where(Topic.status == TopicStatus.AVAILABLE).order_by(Topic.created_at.desc())
        )
    }
    recommendations = call_assistant(
        ai_assistant.recommend_topics,
        payload.interests.strip(),
        student.program,
        [to_topic_context(topic) for topic in topics.values()],
    )
    return [
        TopicRecommendation(
            topic_id=item.topic_id,
            title=topics[item.topic_id].title,
            research_line=topics[item.topic_id].research_line,
            professor_name=topics[item.topic_id].professor.full_name,
            fit_score=item.fit_score,
            reason=item.reason,
        )
        for item in recommendations
    ]
