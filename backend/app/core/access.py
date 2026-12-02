import re

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyCookie

from app.services import auth_client
from app.services.auth_client import Identity

access_cookie = APIKeyCookie(name=auth_client.ACCESS_COOKIE, auto_error=False)
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def get_current_user(
    request: Request,
    token: str | None = Depends(access_cookie),
) -> Identity:
    if not token or not TOKEN_PATTERN.fullmatch(token):
        raise HTTPException(status_code=401, detail="Войдите в систему")

    if (
        request.method in {"POST", "PATCH", "PUT", "DELETE"}
        and request.headers.get("X-DPO-Request") != "1"
    ):
        raise HTTPException(
            status_code=403,
            detail="Для этого запроса нужен заголовок X-DPO-Request: 1",
        )

    try:
        return auth_client.get_identity(token)
    except auth_client.InvalidSession:
        raise HTTPException(status_code=401, detail="Войдите в систему заново")
    except auth_client.AuthServiceUnavailable:
        raise HTTPException(status_code=503, detail="Сервис входа недоступен")
    except auth_client.InvalidIdentityResponse:
        raise HTTPException(status_code=502, detail="Сервис входа вернул некорректный ответ")


def require_employee(user: Identity = Depends(get_current_user)) -> Identity:
    if user.role != "user":
        raise HTTPException(status_code=403, detail="Подбор доступен сотруднику")
    return user


def require_methodist(user: Identity = Depends(get_current_user)) -> Identity:
    if user.role != "methodist":
        raise HTTPException(status_code=403, detail="Действие доступно методисту")
    return user

def require_hr(user: Identity = Depends(get_current_user)) -> Identity:
    if user.role != "hr":
        raise HTTPException(status_code=403, detail="Отчёт доступен HR")
    return user