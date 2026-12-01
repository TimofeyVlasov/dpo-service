import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models import Course, Recommendation, RecommendationItem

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