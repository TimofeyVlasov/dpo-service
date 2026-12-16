import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models import Course, Recommendation, RecommendationItem

from datetime import datetime, timedelta, timezone
from functools import partial

import httpx

from app.core.config import settings
from app.models import CourseCompetency
from app.services import profile_client

EMPLOYEE = "test-employee"
OTHER_EMPLOYEE = "other-employee"


def make_recommendation(user_id: str, course: Course) -> Recommendation:
    return Recommendation(
        user_id=user_id,
        mode="gaps",
        direction="BACKEND",
        profile_snapshot={"user_id": user_id, "direction": "BACKEND", "skills": []},
        total_contribution=0.5,
        items=[
            RecommendationItem(
                course=course,
                rank=1,
                label="best",
                contribution=0.5,
                score=75,
            )
        ],
    )


@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def data(engine):
    with Session(engine) as db:
        course = Course(
            external_id="test-sql",
            title="Курс SQL",
            url="https://example.com/sql",
            provider="Тестовая платформа",
            status="published",
        )
        other_course = Course(
            external_id="test-python",
            title="Курс Python",
            url="https://example.com/python",
            provider="Тестовая платформа",
            status="published",
        )
        first = make_recommendation(EMPLOYEE, course)
        second = make_recommendation(EMPLOYEE, course)
        foreign = make_recommendation(OTHER_EMPLOYEE, course)
        db.add_all([first, second, foreign, other_course])
        db.commit()

        return {
            "course": course.id,
            "other_course": other_course.id,
            "first": first.id,
            "second": second.id,
            "foreign": foreign.id,
        }


@pytest.fixture
def client(engine, as_identity):
    def override_get_db():
        with Session(engine) as db:
            yield db

    as_identity(EMPLOYEE, "user")
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def enroll(client, data, *, recommendation="first", course="course"):
    return client.post(
        "/enrollments",
        json={
            "recommendation_id": data[recommendation],
            "course_id": data[course],
        },
    )


def test_employee_enrolls_starts_and_completes_course(client, data):
    response = enroll(client, data)
    assert response.status_code == 201
    record = response.json()
    assert record["status"] == "enrolled"
    assert record["recommendation_id"] == data["first"]
    assert record["course_id"] == data["course"]
    assert record["created_at"]
    assert record["started_at"] is None
    assert record["completed_at"] is None

    path = f"/enrollments/{record['id']}/status"
    response = client.patch(path, json={"status": "in_progress"})
    assert response.status_code == 200
    started = response.json()
    assert started["status"] == "in_progress"
    assert started["started_at"]
    assert started["completed_at"] is None

    response = client.patch(path, json={"status": "completed"})
    assert response.status_code == 200
    completed = response.json()
    assert completed["status"] == "completed"
    assert completed["started_at"] == started["started_at"]
    assert completed["completed_at"]

    retry = client.patch(path, json={"status": "completed"})
    assert retry.status_code == 200
    assert retry.json()["completed_at"] == completed["completed_at"]
    assert client.get("/enrollments").json() == [completed]


def test_cannot_enroll_in_course_absent_from_recommendation(client, data):
    assert enroll(client, data, course="other_course").status_code == 404


def test_cannot_use_other_employees_recommendation(client, data):
    assert enroll(client, data, recommendation="foreign").status_code == 404


def test_cannot_enroll_in_archived_course(client, data, engine):
    with Session(engine) as db:
        course = db.get(Course, data["course"])
        course.status = "archived"
        db.commit()

    assert enroll(client, data).status_code == 409


def test_cannot_enroll_twice_even_from_another_recommendation(client, data):
    assert enroll(client, data).status_code == 201
    assert enroll(client, data, recommendation="second").status_code == 409
    assert len(client.get("/enrollments").json()) == 1


def test_cannot_skip_or_roll_back_status(client, data):
    response = enroll(client, data)
    assert response.status_code == 201
    path = f"/enrollments/{response.json()['id']}/status"

    assert client.patch(path, json={"status": "completed"}).status_code == 409
    assert client.patch(path, json={"status": "in_progress"}).status_code == 200
    assert client.patch(path, json={"status": "enrolled"}).status_code == 409
    assert client.get("/enrollments").json()[0]["status"] == "in_progress"


def test_employee_cannot_see_or_edit_another_employees_enrollment(
    client, data, as_identity
):
    response = enroll(client, data)
    assert response.status_code == 201
    enrollment_id = response.json()["id"]

    as_identity(OTHER_EMPLOYEE, "user")

    assert client.get("/enrollments").json() == []
    response = client.patch(
        f"/enrollments/{enrollment_id}/status", json={"status": "in_progress"}
    )
    assert response.status_code == 404


def test_hr_cannot_use_employee_enrollments_route(client, as_identity):
    as_identity("test-hr", "hr")

    assert client.get("/enrollments").status_code == 403

REASSESSMENT_USER = "63559e68-59d5-4610-b13c-baf7a14f7256"


@pytest.mark.parametrize(
    ("attempt_offset", "rating", "expected_status", "expected_delta"),
    [
        (timedelta(minutes=1), 65, "ready", 25),
        (timedelta(minutes=1), 40, "ready", 0),
        (timedelta(minutes=1), 30, "ready", -10),
        (timedelta(0), 65, "awaiting_retest", None),
        (timedelta(minutes=-1), 65, "awaiting_retest", None),
        (None, 100, "awaiting_retest", None),
    ],
)
def test_reassessment_requires_a_test_after_completion(
    client, data, engine, as_identity, monkeypatch,
    attempt_offset, rating, expected_status, expected_delta,
):
    as_identity(REASSESSMENT_USER, "user")
    with Session(engine) as db:
        rec = db.get(Recommendation, data["first"])
        rec.user_id = REASSESSMENT_USER
        rec.profile_snapshot = {
            "user_id": REASSESSMENT_USER,
            "direction": "BACKEND",
            "skills": [{"skill": "SQL", "level": 40, "target": 70}],
        }
        db.add(
            CourseCompetency(
                course_id=data["course"],
                skill_code="SQL",
                from_level=40,
                to_level=80,
            )
        )
        db.commit()

    created = enroll(client, data)
    assert created.status_code == 201
    enrollment_id = created.json()["id"]
    path = f"/enrollments/{enrollment_id}"

    started = client.patch(f"{path}/status", json={"status": "in_progress"})
    assert started.status_code == 200
    completed = client.patch(f"{path}/status", json={"status": "completed"})
    assert completed.status_code == 200
    completed_at = datetime.fromisoformat(completed.json()["completed_at"])
    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=timezone.utc)

    old = (completed_at - timedelta(days=1)).isoformat()
    if attempt_offset is None:
        attempts = [{"finished_at": None}]
    else:
        attempts = [
            {"finished_at": old},
            {"finished_at": (completed_at + attempt_offset).isoformat()},
            {"finished_at": None},
        ]

    def handle(request):
        assert request.method == "GET"
        assert request.url.path == f"/dpo/{REASSESSMENT_USER}/latest"
        return httpx.Response(
            200,
            json={
                "userId": REASSESSMENT_USER,
                "area": "Backend",
                "competencies": [
                    {
                        "direction": "BACKEND",
                        "skill": "SQL",
                        "rating": rating,
                        "target": 70,
                        "last_attempts": attempts,
                    }
                ],
            },
        )

    monkeypatch.setattr(
        settings, "accreditation_base_url", "http://accreditation.test"
    )
    monkeypatch.setattr(
        profile_client,
        "fetch_profile",
        partial(profile_client.fetch_profile, transport=httpx.MockTransport(handle)),
    )

    response = client.get(f"{path}/reassessment")
    assert response.status_code == 200
    result = response.json()
    assert result["enrollment_id"] == enrollment_id
    assert result["course_id"] == data["course"]

    skill, = result["skills"]
    assert skill["skill"] == "SQL"
    assert skill["status"] == expected_status
    assert skill["before_level"] == 40
    assert skill["after_level"] == (rating if expected_status == "ready" else None)
    assert skill["delta"] == expected_delta
    if expected_status == "ready":
        assert datetime.fromisoformat(skill["reassessed_at"]) == (
            completed_at + attempt_offset
        )
    else:
        assert skill["reassessed_at"] is None


def test_reassessment_requires_own_completed_enrollment(client, data, as_identity):
    created = enroll(client, data)
    assert created.status_code == 201
    path = f"/enrollments/{created.json()['id']}/reassessment"

    assert client.get(path).status_code == 409

    as_identity(OTHER_EMPLOYEE, "user")
    assert client.get(path).status_code == 404
