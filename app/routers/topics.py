"""Thesis topic endpoints: browse, search, publish, edit, close and duplicate detection."""
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import ai_assistant
from ..database import get_db
from ..errors import ApiError
from ..models import ApplicationStatus, ClosureReason, Topic, TopicStatus, User, UserRole, utc_now
from ..schemas import (
    SimilarityRequest,
    SimilarityResult,
    SimilarTopic,
    TopicCreate,
    TopicCreateResult,
    TopicOut,
    TopicUpdate,
)
from ..security import get_current_user, professor_or_admin
from ..serializers import topic_to_out
from ..similarity import BLOCKING_THRESHOLD, WARNING_THRESHOLD, rank_similar, topic_text

router = APIRouter(prefix="/api/topics", tags=["topics"])


def to_topic_context(topic: Topic) -> ai_assistant.TopicContext:
    return ai_assistant.TopicContext(
        id=topic.id,
        title=topic.title,
        description=topic.description,
        keywords=topic.keywords,
        research_line=topic.research_line,
        status=topic.status.value,
        professor_name=topic.professor.full_name,
    )


def find_similar_topics(
    db: Session,
    title: str,
    description: str,
    keywords: str,
    exclude_topic_id: int | None = None,
    semantic: bool = True,
) -> SimilarityResult:
    """Compare a candidate idea with every non-closed topic in the bank.

    Two engines run side by side and the highest score per topic wins:
    - lexical: TF-IDF + cosine similarity (always available, offline);
    - semantic: Claude judges whether two topics are the same thesis in different words.
    """
    query = select(Topic).where(Topic.status != TopicStatus.CLOSED).order_by(Topic.created_at.desc())
    if exclude_topic_id is not None:
        query = query.where(Topic.id != exclude_topic_id)
    topics = {topic.id: topic for topic in db.scalars(query)}

    corpus = [(t.id, topic_text(t.title, t.description, t.keywords)) for t in topics.values()]
    best: dict[int, tuple[float, str, str]] = {
        topic_id: (score, "lexical", "")
        for topic_id, score in rank_similar(topic_text(title, description, keywords), corpus, limit=len(corpus))
    }

    semantic_used = False
    if semantic and topics and ai_assistant.is_enabled():
        try:
            matches = ai_assistant.find_semantic_duplicates(
                title, description, keywords, [to_topic_context(t) for t in topics.values()]
            )
            semantic_used = True
        except ai_assistant.AiUnavailableError:
            matches = []  # degrade to lexical-only detection
        for match in matches:
            if match.score >= best.get(match.topic_id, (0.0, "", ""))[0]:
                best[match.topic_id] = (match.score, "semantic", match.reason)

    ranked = sorted(
        ((topic_id, *values) for topic_id, values in best.items() if values[0] >= WARNING_THRESHOLD),
        key=lambda item: item[1],
        reverse=True,
    )[:5]
    return SimilarityResult(
        semantic_used=semantic_used,
        matches=[
            SimilarTopic(
                topic_id=topic_id,
                title=topics[topic_id].title,
                status=topics[topic_id].status,
                professor_name=topics[topic_id].professor.full_name,
                score=score,
                is_duplicate=score >= BLOCKING_THRESHOLD,
                method=method,
                reason=reason,
            )
            for topic_id, score, method, reason in ranked
        ],
    )


def raise_if_duplicate(result: SimilarityResult, code: str, message: str) -> None:
    duplicates = [item for item in result.matches if item.is_duplicate]
    if duplicates:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            code,
            message,
            similar_topics=[item.model_dump(mode="json") for item in duplicates],
        )


def get_owned_topic(db: Session, topic_id: int, user: User) -> Topic:
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "topic_not_found", "Topic not found.")
    if user.role != UserRole.ADMIN and topic.professor_id != user.id:
        raise ApiError(status.HTTP_403_FORBIDDEN, "topic_not_owner", "Only the professor who published the topic can change it.")
    return topic


@router.get("", response_model=list[TopicOut])
def list_topics(
    q: str | None = Query(default=None, description="Free text: title, description or keywords"),
    topic_status: TopicStatus | None = Query(default=None, alias="status"),
    research_line: str | None = None,
    program: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = select(Topic).order_by(Topic.created_at.desc())
    if q:
        pattern = f"%{q.strip()}%"
        query = query.where(
            or_(Topic.title.ilike(pattern), Topic.description.ilike(pattern), Topic.keywords.ilike(pattern))
        )
    if topic_status:
        query = query.where(Topic.status == topic_status)
    if research_line:
        query = query.where(Topic.research_line == research_line)
    if program:
        query = query.where(Topic.program == program)
    return [topic_to_out(topic) for topic in db.scalars(query)]


@router.get("/filters")
def list_filters(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Distinct values used by the search filters in the UI."""
    lines = db.scalars(select(Topic.research_line).distinct().order_by(Topic.research_line)).all()
    programs = db.scalars(select(Topic.program).distinct().order_by(Topic.program)).all()
    return {"research_lines": lines, "programs": programs}


@router.get("/mine", response_model=list[TopicOut])
def list_my_topics(db: Session = Depends(get_db), user: User = Depends(professor_or_admin)):
    query = select(Topic).where(Topic.professor_id == user.id).order_by(Topic.created_at.desc())
    return [topic_to_out(topic) for topic in db.scalars(query)]


@router.post("/similarity", response_model=SimilarityResult)
def check_similarity(payload: SimilarityRequest, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Lets anyone check whether an idea is already in the bank before proposing it."""
    return find_similar_topics(
        db, payload.title, payload.description, payload.keywords, payload.exclude_topic_id, payload.semantic
    )


@router.get("/{topic_id}", response_model=TopicOut)
def get_topic(topic_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "topic_not_found", "Topic not found.")
    return topic_to_out(topic)


@router.post("", response_model=TopicCreateResult, status_code=status.HTTP_201_CREATED)
def create_topic(payload: TopicCreate, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)):
    similar = find_similar_topics(db, payload.title, payload.description, payload.keywords)
    raise_if_duplicate(similar, "duplicate_topic", "An equivalent topic already exists in the bank.")
    topic = Topic(**payload.model_dump(), professor_id=user.id)
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return TopicCreateResult(topic=topic_to_out(topic), similar_topics=similar.matches)


@router.put("/{topic_id}", response_model=TopicOut)
def update_topic(
    topic_id: int, payload: TopicUpdate, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)
):
    topic = get_owned_topic(db, topic_id, user)
    if topic.accepted_count > 0:
        raise ApiError(status.HTTP_409_CONFLICT, "topic_has_students", "A topic with accepted students cannot be edited.")
    changes = payload.model_dump(exclude_unset=True)
    if {"title", "description", "keywords"} & changes.keys():
        merged = {
            "title": changes.get("title", topic.title),
            "description": changes.get("description", topic.description),
            "keywords": changes.get("keywords", topic.keywords),
        }
        similar = find_similar_topics(db, **merged, exclude_topic_id=topic.id)
        raise_if_duplicate(similar, "duplicate_topic_on_update", "These changes would duplicate an existing topic.")
    for field, value in changes.items():
        setattr(topic, field, value)
    db.commit()
    db.refresh(topic)
    return topic_to_out(topic)


@router.post("/{topic_id}/close", response_model=TopicOut)
def close_topic(topic_id: int, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)):
    """Withdraws a topic; pending applications are automatically rejected."""
    topic = get_owned_topic(db, topic_id, user)
    if topic.accepted_count > 0:
        raise ApiError(status.HTTP_409_CONFLICT, "topic_has_students", "A topic with accepted students cannot be closed.")
    topic.status = TopicStatus.CLOSED
    now = utc_now()
    for application in topic.applications:
        if application.status == ApplicationStatus.PENDING:
            application.status = ApplicationStatus.REJECTED
            application.closure_reason = ClosureReason.TOPIC_CLOSED
            application.reviewed_at = now
    db.commit()
    db.refresh(topic)
    return topic_to_out(topic)


@router.post("/{topic_id}/reopen", response_model=TopicOut)
def reopen_topic(topic_id: int, db: Session = Depends(get_db), user: User = Depends(professor_or_admin)):
    topic = get_owned_topic(db, topic_id, user)
    if topic.status != TopicStatus.CLOSED:
        raise ApiError(status.HTTP_409_CONFLICT, "topic_not_closed", "Only closed topics can be reopened.")
    similar = find_similar_topics(db, topic.title, topic.description, topic.keywords, exclude_topic_id=topic.id)
    raise_if_duplicate(similar, "duplicate_topic_on_reopen", "An equivalent topic was published while this one was closed.")
    topic.status = TopicStatus.AVAILABLE
    db.commit()
    db.refresh(topic)
    return topic_to_out(topic)
