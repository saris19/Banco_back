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
