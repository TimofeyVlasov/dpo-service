from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models import Course, Enrollment, Recommendation


URL = "/hr/enrollments"


@pytest.fixture
def report_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as db:
            sql = Course(
                external_id="hr-sql",
                title="Курс SQL",
                url="https://example.com/sql",
                provider="Тестовая платформа",
                status="archived",
            )
            python = Course(
                external_id="hr-python",
                title="Курс Python",
                url="https://example.com/python",
                provider="Тестовая платформа",
                status="published",
            )
            first = Recommendation(
                user_id="employee-1",
                mode="gaps",
                direction="BACKEND",
                profile_snapshot={},
            )
            second = Recommendation(
                user_id="employee-2",
                mode="gaps",
                direction="BACKEND",
                profile_snapshot={},
            )
            db.add_all([sql, python, first, second])
            db.flush()

            created_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
            completed_at = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
            db.add_all([
                Enrollment(
                    id=1,
                    user_id="employee-1",
                    recommendation_id=first.id,
                    course_id=sql.id,
                    status="completed",
                    created_at=created_at,
                    started_at=created_at,
                    completed_at=completed_at,
                ),
                Enrollment(
                    id=2,
                    user_id="employee-2",
                    recommendation_id=second.id,
                    course_id=sql.id,
                    status="in_progress",
                    created_at=created_at,
                    started_at=created_at,
                ),
                Enrollment(
                    id=3,
                    user_id="employee-1",
                    recommendation_id=first.id,
                    course_id=python.id,
                    status="enrolled",
                    created_at=created_at,
                ),
            ])
            sql_id = sql.id
            db.commit()

        def override_get_db():
            with Session(engine) as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)
        with TestClient(app) as client:
            yield client, sql_id
    finally:
        engine.dispose()


def test_hr_sees_enrollments_of_different_employees(report_client, as_identity):
    client, _ = report_client
    as_identity("test-hr", "hr")

    response = client.get(URL)
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 3
    assert [item["id"] for item in data["items"]] == [3, 2, 1]
    assert {item["user_id"] for item in data["items"]} == {
        "employee-1", "employee-2"
    }
    completed = data["items"][-1]
    assert completed["course_title"] == "Курс SQL"
    assert completed["status"] == "completed"
    assert completed["completed_at"] is not None


def test_filters_work_together(report_client, as_identity):
    client, sql_id = report_client
    as_identity("test-hr", "hr")

    params = {"user_id": "employee-1", "course_id": sql_id, "status": "completed"}
    response = client.get(URL, params=params)

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert [item["id"] for item in data["items"]] == [1]

    params["status"] = "in_progress"
    response = client.get(URL, params=params)
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


def test_total_counts_all_filtered_rows_before_pagination(report_client, as_identity):
    client, sql_id = report_client
    as_identity("test-hr", "hr")

    response = client.get(URL, params={"course_id": sql_id, "limit": 1, "offset": 1})

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert [item["id"] for item in data["items"]] == [1]


@pytest.mark.parametrize("role", ["user", "methodist"])
def test_report_rejects_other_roles(report_client, as_identity, role):
    client, _ = report_client
    as_identity("test-account", role)

    assert client.get(URL).status_code == 403


def test_report_requires_login(report_client):
    client, _ = report_client

    assert client.get(URL).status_code == 401


@pytest.mark.parametrize("params", [
    {"status": "unknown"},
    {"limit": 201},
    {"offset": -1},
    {"course_id": 0},
])
def test_report_rejects_invalid_filters(report_client, as_identity, params):
    client, _ = report_client
    as_identity("test-hr", "hr")

    assert client.get(URL, params=params).status_code == 422