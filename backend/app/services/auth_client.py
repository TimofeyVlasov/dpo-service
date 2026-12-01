from dataclasses import dataclass
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings

ACCESS_COOKIE = "access_token_cookie"


class InvalidSession(Exception):
    """Сервис входа отклонил токен."""


class AuthServiceUnavailable(Exception):
    """Сервис входа недоступен."""


class InvalidIdentityResponse(Exception):
    """В ответе нет корректного ID или роли."""


@dataclass(frozen=True)
class Identity:
    user_id: str
    role: str


class RemoteIdentity(BaseModel):
    uid: UUID
    role: str = Field(min_length=1)


def fetch_identity(
    token: str,
    base_url: str,
    timeout: float,
    *,
    transport: httpx.BaseTransport | None = None,
) -> Identity:
    url = f"{base_url.rstrip('/')}/profile/getuserinfo"

    try:
        with httpx.Client(
            timeout=timeout,
            transport=transport,
            cookies={ACCESS_COOKIE: token},
        ) as client:
            response = client.get(url)
    except httpx.RequestError as error:
        raise AuthServiceUnavailable("не удалось связаться с сервисом входа") from error

    if response.status_code in (401, 403):
        raise InvalidSession("токен недействителен или истёк")
    if response.status_code == 429 or response.status_code >= 500:
        raise AuthServiceUnavailable("сервис входа временно недоступен")
    if response.status_code != 200:
        raise InvalidIdentityResponse("неожиданный статус ответа сервиса входа")

    try:
        identity = RemoteIdentity.model_validate_json(response.content)
    except ValidationError as error:
        raise InvalidIdentityResponse("ожидались uid и role") from error

    return Identity(user_id=str(identity.uid), role=identity.role)


def get_identity(token: str) -> Identity:
    base_url = settings.accreditation_base_url
    if base_url is None:
        raise AuthServiceUnavailable("не указан адрес сервиса входа")

    return fetch_identity(token, str(base_url), settings.accreditation_timeout)