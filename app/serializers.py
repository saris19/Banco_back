"""Convert ORM objects into response schemas."""
from .models import Application, Milestone, MilestoneStatus, Topic
from .schemas import ApplicationOut, MilestoneOut, ProgressSummary, ThesisTrackOut, TopicOut


def topic_to_out(topic: Topic) -> TopicOut:
    return TopicOut(
        id=topic.id,
        title=topic.title,
        description=topic.description,
        research_line=topic.research_line,
        program=topic.program,
        keywords=topic.keywords,
        max_students=topic.max_students,
        status=topic.status,
        professor_id=topic.professor_id,
        professor_name=topic.professor.full_name,
        accepted_count=topic.accepted_count,
        pending_count=topic.pending_count,
        created_at=topic.created_at,
    )


def application_to_out(application: Application) -> ApplicationOut:
    return ApplicationOut(
        id=application.id,
        topic_id=application.topic_id,
        topic_title=application.topic.title,
        student_id=application.student_id,
        student_name=application.student.full_name,
        student_email=application.student.email,
        motivation=application.motivation,
        status=application.status,
        feedback=application.feedback,
        closure_reason=application.closure_reason,
        created_at=application.created_at,
        reviewed_at=application.reviewed_at,
    )


def milestone_to_out(milestone: Milestone) -> MilestoneOut:
    return MilestoneOut(
        id=milestone.id,
        application_id=milestone.application_id,
        title=milestone.title,
        description=milestone.description,
        due_date=milestone.due_date,
        status=milestone.status,
        is_overdue=milestone.is_overdue,
        submission_text=milestone.submission_text or "",
        submission_url=milestone.submission_url or "",
        submitted_at=milestone.submitted_at,
        advisor_feedback=milestone.advisor_feedback or "",
        reviewed_at=milestone.reviewed_at,
    )


def progress_of(milestones: list[Milestone]) -> ProgressSummary:
    total = len(milestones)
    approved = sum(1 for m in milestones if m.status == MilestoneStatus.APPROVED)
    return ProgressSummary(
        total=total,
        approved=approved,
        submitted=sum(1 for m in milestones if m.status == MilestoneStatus.SUBMITTED),
        overdue=sum(1 for m in milestones if m.is_overdue),
        percent=round(approved * 100 / total) if total else 0,
    )


def thesis_track_to_out(application: Application) -> ThesisTrackOut:
    topic = application.topic
    milestones = sorted(application.milestones, key=lambda m: (m.due_date, m.id))
    return ThesisTrackOut(
        application_id=application.id,
        topic_id=topic.id,
        topic_title=topic.title,
        research_line=topic.research_line,
        student_id=application.student_id,
        student_name=application.student.full_name,
        student_email=application.student.email,
        advisor_id=topic.professor_id,
        advisor_name=topic.professor.full_name,
        accepted_at=application.reviewed_at,
        progress=progress_of(milestones),
        milestones=[milestone_to_out(m) for m in milestones],
    )
