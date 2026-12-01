from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services import auth_client, catalog, profile_client

UID = "10000000-0000-4000-8000-000000000001"
TOKEN = "test.payload.signature"
WRITE_HEADERS = {"X-DPO-Request": "1"}


@pytest.fixture
def access_client():
    with TestClient(app) as client:
        yield client


@pytest.fixture
def alexey(monkeypatch, use_demo_profiles_by_default):
    original_fetch = auth_client.fetch_identity

    def setup(*, role="user", status_code=200):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "GET"
            assert request.url.path == "/profile/getuserinfo"
            assert request.headers["cookie"] == f"access_token_cookie={TOKEN}"

            if status_code != 200:
                return httpx.Response(status_code)

            payload = {"uid": UID}
            if role is not None:
                payload["role"] = role
            return httpx.Response(200, json=payload)

        monkeypatch.setattr(
            settings,
            "accreditation_base_url",
            "https://accreditation.test",
        )
        monkeypatch.setattr(
            auth_client,
            "fetch_identity",
            partial(original_fetch, transport=httpx.MockTransport(handler)),
        )

    return setup


def set_token(client: TestClient) -> None:
    client.cookies.set("access_token_cookie", TOKEN)


def test_recommendations_require_login(access_client):
    response = access_client.post("/recommendations", json={}, headers=WRITE_HEADERS)
    assert response.status_code == 401


def test_cookie_write_requires_dpo_header(access_client):
    set_token(access_client)

    response = access_client.post("/recommendations", json={})

    assert response.status_code == 403
    assert "X-DPO-Request" in response.json()["detail"]


@pytest.mark.parametrize("upstream, expected", [(401, 401), (500, 503)])
def test_login_service_status(access_client, alexey, upstream, expected):
    alexey(status_code=upstream)
    set_token(access_client)

    response = access_client.post("/recommendations", json={}, headers=WRITE_HEADERS)

    assert response.status_code == expected


@pytest.mark.parametrize(
    "role, method, path",
    [
        ("user", "PATCH", "/admin/courses/1"),
        ("hr", "POST", "/admin/courses/1/suggest-markup"),
        ("methodist", "POST", "/recommendations"),
    ],
)
def test_role_cannot_use_someone_elses_action(
    access_client, alexey, role, method, path
):
    alexey(role=role)
    set_token(access_client)

    response = access_client.request(method, path, json={}, headers=WRITE_HEADERS)

    assert response.status_code == 403


def test_methodist_can_read_catalog(access_client, alexey, monkeypatch):
    alexey(role="methodist")
    set_token(access_client)
    monkeypatch.setattr(
        catalog,
        "list_courses",
        lambda *args: {"items": [], "total": 0, "limit": 50, "offset": 0},
    )

    response = access_client.get("/admin/courses")

    assert response.status_code == 200


def test_recommendations_use_confirmed_user_id(access_client, alexey, monkeypatch):
    alexey()
    set_token(access_client)
    requested_ids = []

    def get_profile(user_id):
        requested_ids.append(user_id)
        raise profile_client.ProfileNotFound(user_id)

    monkeypatch.setattr(profile_client, "get_profile", get_profile)

    response = access_client.post("/recommendations", json={}, headers=WRITE_HEADERS)

    assert response.status_code == 404
    assert requested_ids == [UID]


def test_recommendations_reject_user_id_in_body(access_client, alexey):
    alexey()
    set_token(access_client)

    response = access_client.post(
        "/recommendations",
        json={"user_id": "10000000-0000-4000-8000-000000000002"},
        headers=WRITE_HEADERS,
    )

    assert response.status_code == 422


def test_missing_role_is_invalid_identity_response(access_client, alexey):
    alexey(role=None)
    set_token(access_client)

    response = access_client.post("/recommendations", json={}, headers=WRITE_HEADERS)

    assert response.status_code == 502