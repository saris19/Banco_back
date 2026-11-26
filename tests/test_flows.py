"""End-to-end API tests for the main business rules.

Run with:  pytest -q

The Claude API is never called: the AI is disabled by default in the test
run and the AI tests replace the model call with a deterministic fake.
"""
import os
import tempfile
from datetime import date, timedelta

import pytest

_db_file = os.path.join(tempfile.mkdtemp(), "test.db")
# Set TEST_DATABASE_URL to run the suite against PostgreSQL (fresh, empty database).
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", f"sqlite:///{_db_file}")
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

from fastapi.testclient import TestClient  # noqa: E402

from app import ai_assistant  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "demo1234"
STUDENT = "camila.ortiz@demo.edu.co"
ADVISEE = "juan.erazo@demo.edu.co"
RIVAL = "valentina.chamorro@demo.edu.co"
LAURA = "laura.benavides@demo.edu.co"
ANDRES = "andres.munoz@demo.edu.co"
ADMIN = "admin@demo.edu.co"


@pytest.fixture(scope="module")
def server():
    with TestClient(app) as client:  # runs lifespan -> creates tables + demo data
        yield client


def login(email: str) -> TestClient:
    client = TestClient(app)
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client


def error_code(response) -> str:
    return response.json()["detail"]["code"]


def topic_by_title(client: TestClient, title: str) -> dict:
    return next(t for t in client.get("/api/topics").json() if t["title"] == title)


# ---------- Auth & permissions ----------


def test_login_rejects_wrong_password(server):
    response = TestClient(app).post("/api/auth/login", json={"email": STUDENT, "password": "bad"})
    assert response.status_code == 401
    assert error_code(response) == "invalid_credentials"


def test_requires_authentication(server):
    response = TestClient(app).get("/api/topics")
    assert response.status_code == 401
    assert error_code(response) == "auth_required"


def test_student_cannot_publish_topics(server):
    response = login(STUDENT).post(
        "/api/topics",
        json={
            "title": "Un tema cualquiera de prueba",
            "description": "Descripción suficientemente larga para pasar la validación.",
            "research_line": "Pruebas",
            "program": "Ingeniería de Software",
        },
    )
    assert response.status_code == 403
    assert error_code(response) == "forbidden"


# ---------- Duplicate detection ----------


def test_duplicate_topic_is_blocked(server):
    response = login(ANDRES).post(
        "/api/topics",
        json={
            "title": "Monitoreo de la calidad del aire en Pasto con sensores IoT",
            "description": "Red de sensores IoT de bajo costo para medir material particulado y calidad del aire "
            "en tiempo real en sectores de la ciudad de Pasto con alertas.",
            "research_line": "Internet de las cosas",
            "program": "Ingeniería de Software",
            "keywords": "IoT, sensores, calidad del aire",
        },
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "duplicate_topic"
    assert detail["similar_topics"][0]["is_duplicate"] is True
    assert detail["similar_topics"][0]["method"] == "lexical"


def test_similarity_check_finds_taken_topic(server):
    response = login(STUDENT).post(
        "/api/topics/similarity",
        json={"title": "Pruebas de seguridad OWASP en aplicaciones web de la universidad", "description": ""},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["semantic_used"] is False  # AI disabled in tests
    assert result["matches"] and result["matches"][0]["status"] == "assigned"


def test_original_topic_is_published(server):
    response = login(LAURA).post(
        "/api/topics",
        json={
            "title": "Realidad virtual para la enseñanza de anatomía básica",
            "description": "Entorno de realidad virtual que permita a estudiantes de primeros semestres explorar "
            "modelos tridimensionales del cuerpo humano con guías interactivas.",
            "research_line": "Realidad virtual",
            "program": "Ingeniería de Software",
            "keywords": "realidad virtual, educación, 3D",
            "max_students": 1,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["topic"]["status"] == "available"


# ---------- Applications ----------


def test_full_application_flow(server):
    student = login(STUDENT)
    professor = login(LAURA)
    vr_topic = topic_by_title(student, "Realidad virtual para la enseñanza de anatomía básica")
    chatbot = topic_by_title(student, "Chatbot de orientación para trámites académicos de la facultad")
    owasp = topic_by_title(student, "Evaluación de seguridad de aplicaciones web institucionales con OWASP")

    taken = student.post("/api/applications", json={"topic_id": owasp["id"], "motivation": "x" * 30})
    assert taken.status_code == 409 and error_code(taken) == "topic_unavailable"

    first = student.post("/api/applications", json={"topic_id": vr_topic["id"], "motivation": "Me apasiona la RV " * 3})
    second = student.post("/api/applications", json={"topic_id": chatbot["id"], "motivation": "Me interesa el NLP " * 3})
    assert first.status_code == 201 and second.status_code == 201

    again = student.post("/api/applications", json={"topic_id": vr_topic["id"], "motivation": "otra vez " * 5})
    assert again.status_code == 409 and error_code(again) == "already_applied"

    rival = login(RIVAL)
    rival_app = rival.post("/api/applications", json={"topic_id": vr_topic["id"], "motivation": "También quiero " * 3})
    assert rival_app.status_code == 201

    accepted = professor.post(
        f"/api/applications/{first.json()['id']}/review", json={"decision": "accepted", "feedback": "Bienvenida"}
    )
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"

    # topic is now assigned, rival rejected (seats filled), Camila's other application withdrawn
    assert student.get(f"/api/topics/{vr_topic['id']}").json()["status"] == "assigned"
    rival_apps = {a["topic_id"]: a for a in rival.get("/api/applications/mine").json()}
    assert rival_apps[vr_topic["id"]]["status"] == "rejected"
    assert rival_apps[vr_topic["id"]]["closure_reason"] == "seats_filled"
    mine = {a["topic_id"]: a for a in student.get("/api/applications/mine").json()}
    assert mine[chatbot["id"]]["status"] == "withdrawn"
    assert mine[chatbot["id"]]["closure_reason"] == "accepted_elsewhere"

    air = topic_by_title(student, "Monitoreo de calidad del aire en Pasto con sensores IoT de bajo costo")
    blocked = student.post("/api/applications", json={"topic_id": air["id"], "motivation": "x" * 30})
    assert blocked.status_code == 409 and error_code(blocked) == "student_already_assigned"


def test_invalid_review_decision_is_rejected(server):
    pending = login(LAURA).get("/api/applications/received?status=pending").json()
    assert pending
    response = login(LAURA).post(f"/api/applications/{pending[0]['id']}/review", json={"decision": "withdrawn"})
    assert response.status_code == 422


def test_professor_cannot_review_other_professors_applications(server):
    pending = login(LAURA).get("/api/applications/received?status=pending").json()
    assert pending
    response = login(ANDRES).post(f"/api/applications/{pending[0]['id']}/review", json={"decision": "accepted"})
    assert response.status_code == 403
    assert error_code(response) == "application_not_owner"


def test_pending_limit(server):
    client = TestClient(app)
    client.post(
        "/api/auth/register",
        json={"full_name": "Estudiante Nuevo", "email": "nuevo@demo.edu.co", "password": "secret1"},
    )
    professor = login(ANDRES)
    subjects = [
        ("blockchain", "cadenas de bloques"),
        ("drones", "vuelo autónomo"),
        ("compiladores", "análisis léxico"),
        ("videojuegos", "motores gráficos"),
    ]
    ids = []
    for index, (subject, detail) in enumerate(subjects):
        created = professor.post(
            "/api/topics",
            json={
                "title": f"Tema experimental número {index} sobre {subject}",
                "description": f"Descripción detallada del tema {detail} con suficiente longitud.",
                "research_line": "Pruebas",
                "program": "Ingeniería de Software",
            },
        )
        assert created.status_code == 201, created.text
        ids.append(created.json()["topic"]["id"])
    results = [
        client.post("/api/applications", json={"topic_id": tid, "motivation": "Quiero trabajar en esto " * 2})
        for tid in ids
    ]
    assert [r.status_code for r in results] == [201, 201, 201, 409]
    assert error_code(results[-1]) == "pending_limit_reached"


# ---------- Milestones ----------


def advisee_track(client: TestClient) -> dict:
    tracks = client.get("/api/milestones/tracks").json()
    return next(t for t in tracks if t["student_email"] == ADVISEE)


def test_seeded_track_reports_progress_and_overdue(server):
    track = advisee_track(login(ADVISEE))
    assert track["advisor_name"] == "Andrés Muñoz Guerrero"
    progress = track["progress"]
    assert progress == {"total": 4, "approved": 1, "submitted": 1, "overdue": 1, "percent": 25}
    assert [m["is_overdue"] for m in track["milestones"]] == [False, False, True, False]


def test_tracks_are_scoped_by_role(server):
    assert [t["student_email"] for t in login(ADVISEE).get("/api/milestones/tracks").json()] == [ADVISEE]
    andres_students = {t["student_email"] for t in login(ANDRES).get("/api/milestones/tracks").json()}
    assert andres_students == {ADVISEE}
    assert len(login(ADMIN).get("/api/milestones/tracks").json()) >= 2
    track_id = advisee_track(login(ADVISEE))["application_id"]
    assert login(RIVAL).get(f"/api/milestones/tracks/{track_id}").status_code == 403


def test_milestone_lifecycle(server):
    advisor = login(ANDRES)
    student = login(ADVISEE)
    track_id = advisee_track(student)["application_id"]
    due = (date.today() + timedelta(days=20)).isoformat()

    past = advisor.post(
        "/api/milestones",
        json={"application_id": track_id, "title": "Hito atrasado", "due_date": "2000-01-01"},
    )
    assert past.status_code == 422 and error_code(past) == "due_date_in_past"

    other_professor = login(LAURA).post(
        "/api/milestones", json={"application_id": track_id, "title": "Intruso", "due_date": due}
    )
    assert other_professor.status_code == 403

    created = advisor.post(
        "/api/milestones",
        json={"application_id": track_id, "title": "Prototipo de pruebas", "description": "Script automatizado.", "due_date": due},
    )
    assert created.status_code == 201, created.text
    milestone_id = created.json()["id"]

    # the student cannot review, the advisor cannot review before a delivery
    assert student.post(f"/api/milestones/{milestone_id}/review", json={"decision": "approved"}).status_code == 403
    early = advisor.post(f"/api/milestones/{milestone_id}/review", json={"decision": "approved"})
    assert early.status_code == 409 and error_code(early) == "milestone_not_reviewable"

    submission = {"submission_text": "Adjunto el script de pruebas con ZAP y su documentación.", "submission_url": "https://drive.example.com/script"}
    submitted = student.post(f"/api/milestones/{milestone_id}/submit", json=submission)
    assert submitted.status_code == 200 and submitted.json()["status"] == "submitted"
    assert student.post(f"/api/milestones/{milestone_id}/submit", json=submission).status_code == 409

    no_feedback = advisor.post(f"/api/milestones/{milestone_id}/review", json={"decision": "needs_changes"})
    assert no_feedback.status_code == 422 and error_code(no_feedback) == "feedback_required"

    changes = advisor.post(
        f"/api/milestones/{milestone_id}/review",
        json={"decision": "needs_changes", "feedback": "Falta el reporte de resultados."},
    )
    assert changes.json()["status"] == "needs_changes"

    resubmitted = student.post(f"/api/milestones/{milestone_id}/submit", json=submission)
    assert resubmitted.json()["status"] == "submitted"
    approved = advisor.post(f"/api/milestones/{milestone_id}/review", json={"decision": "approved", "feedback": "Bien."})
    assert approved.json()["status"] == "approved"

    locked = advisor.put(f"/api/milestones/{milestone_id}", json={"title": "Otro título"})
    assert locked.status_code == 409 and error_code(locked) == "milestone_locked"
    assert advisor.delete(f"/api/milestones/{milestone_id}").status_code == 409

    progress = advisee_track(student)["progress"]
    assert progress["total"] == 5 and progress["approved"] == 2 and progress["percent"] == 40


def test_advisor_can_edit_and_delete_pending_milestone(server):
    advisor = login(ANDRES)
    track_id = advisee_track(advisor)["application_id"]
    due = (date.today() + timedelta(days=30)).isoformat()
    created = advisor.post("/api/milestones", json={"application_id": track_id, "title": "Temporal", "due_date": due}).json()
    edited = advisor.put(f"/api/milestones/{created['id']}", json={"title": "Temporal editado"})
    assert edited.status_code == 200 and edited.json()["title"] == "Temporal editado"
    assert advisor.delete(f"/api/milestones/{created['id']}").status_code == 204


# ---------- Stats ----------


def test_stats(server):
    stats = login(ADMIN).get("/api/admin/stats").json()
    assert stats["topics"]["assigned"] >= 2
    assert stats["professors"] == 2
    assert stats["milestones"]["total"] >= 5


# ---------- AI assistant ----------


def test_ai_disabled_without_credentials(server):
    student = login(STUDENT)
    assert student.get("/api/ai/status").json() == {"enabled": False, "model": None}
    response = login(RIVAL).post("/api/ai/recommendations", json={"interests": "Me gusta la inteligencia artificial"})
    assert response.status_code == 503 and error_code(response) == "ai_disabled"


@pytest.fixture
def fake_claude(monkeypatch):
    """Enables the assistant and answers with canned structured outputs."""
    answers: dict[type, object] = {}
    monkeypatch.setattr(ai_assistant, "is_enabled", lambda: True)
    monkeypatch.setattr(ai_assistant, "_ask", lambda system, prompt, output_model: answers[output_model])
    return answers


def test_semantic_duplicate_is_blocked(server, fake_claude):
    professor = login(LAURA)
    dropout = topic_by_title(professor, "Detección temprana de deserción estudiantil con aprendizaje automático")
    fake_claude[ai_assistant._DuplicateAssessment] = ai_assistant._DuplicateAssessment(
        matches=[
            ai_assistant._SemanticMatch(topic_id=dropout["id"], similarity=0.92, reason="Mismo problema: predecir abandono."),
            ai_assistant._SemanticMatch(topic_id=999_999, similarity=0.99, reason="Unknown id must be ignored."),
        ]
    )
    response = professor.post(
        "/api/topics",
        json={
            "title": "Predicción del abandono universitario usando modelos estadísticos",
            "description": "Anticipar qué alumnos dejarán la carrera combinando calificaciones e interacción "
            "en el aula virtual para que bienestar intervenga a tiempo.",
            "research_line": "Analítica",
            "program": "Ingeniería de Software",
        },
    )
    assert response.status_code == 409
    match = response.json()["detail"]["similar_topics"][0]
    assert match["topic_id"] == dropout["id"]
    assert match["method"] == "semantic" and match["is_duplicate"] is True


def test_live_check_skips_ai(server, fake_claude):
    # No canned answer registered: the AI must not be called when semantic=False.
    response = login(STUDENT).post("/api/topics/similarity", json={"title": "Algo nuevo", "semantic": False})
    assert response.status_code == 200 and response.json()["semantic_used"] is False


def test_recommendations(server, fake_claude):
    student = login(RIVAL)
    air = topic_by_title(student, "Monitoreo de calidad del aire en Pasto con sensores IoT de bajo costo")
    fake_claude[ai_assistant._RecommendationList] = ai_assistant._RecommendationList(
        recommendations=[
            ai_assistant._Recommendation(topic_id=air["id"], fit_score=1.4, reason="Te interesa el hardware."),
        ]
    )
    response = student.post("/api/ai/recommendations", json={"interests": "Me gusta la electrónica y los sensores"})
    assert response.status_code == 200, response.text
    [recommendation] = response.json()
    assert recommendation["title"] == air["title"] and recommendation["fit_score"] == 1.0


def test_milestone_plan_and_feedback_draft(server, fake_claude):
    advisor = login(ANDRES)
    track = advisee_track(advisor)
    fake_claude[ai_assistant._MilestonePlan] = ai_assistant._MilestonePlan(
        milestones=[ai_assistant._PlannedMilestone(title="Pruebas de inyección", description="Informe.", weeks_after_start=3)]
    )
    plan = advisor.post(f"/api/ai/tracks/{track['application_id']}/milestone-plan")
    assert plan.status_code == 200, plan.text
    suggested = plan.json()["milestones"][0]
    assert suggested["title"] == "Pruebas de inyección"
    assert date.fromisoformat(suggested["due_date"]) > date.today()

    submitted = next(m for m in track["milestones"] if m["status"] == "submitted")
    fake_claude[ai_assistant._FeedbackDraft] = ai_assistant._FeedbackDraft(
        suggested_decision="needs_changes", strengths=["Buena revisión"], improvements=["Citar fuentes"], feedback="Buen avance."
    )
    draft = advisor.post(f"/api/ai/milestones/{submitted['id']}/feedback-draft")
    assert draft.status_code == 200 and draft.json()["suggested_decision"] == "needs_changes"
    assert login(LAURA).post(f"/api/ai/milestones/{submitted['id']}/feedback-draft").status_code == 403
