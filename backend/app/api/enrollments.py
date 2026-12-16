from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.access import require_employee
from app.core.database import get_db
from app.schemas.enrollment import EnrollmentCreate, EnrollmentOut, EnrollmentStatusUpdate
from app.schemas.reassessment import ReassessmentOut
from app.services import enrollment, profile_client, reassessment
from app.services.auth_client import Identity

router = APIRouter(prefix="/enrollments", tags=["enrollments"])


@router.post("", response_model=EnrollmentOut, status_code=status.HTTP_201_CREATED)
def create_enrollment(
    body: EnrollmentCreate,
    user: Identity = Depends(require_employee),
    db: Session = Depends(get_db),
):
    try:
        return enrollment.create_enrollment(
            db, user.user_id, body.recommendation_id, body.course_id
        )
    except enrollment.EnrollmentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except enrollment.EnrollmentConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("", response_model=list[EnrollmentOut])
def list_enrollments(
    user: Identity = Depends(require_employee),
    db: Session = Depends(get_db),
):
    return enrollment.list_enrollments(db, user.user_id)


@router.patch("/{enrollment_id}/status", response_model=EnrollmentOut)
def update_enrollment_status(
    enrollment_id: int,
    body: EnrollmentStatusUpdate,
    user: Identity = Depends(require_employee),
    db: Session = Depends(get_db),
):
    try:
        return enrollment.update_status(db, user.user_id, enrollment_id, body.status)
    except enrollment.EnrollmentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except enrollment.EnrollmentConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

@router.get("/{enrollment_id}/reassessment", response_model=ReassessmentOut)
def get_reassessment(
    enrollment_id: int,
    user: Identity = Depends(require_employee),
    db: Session = Depends(get_db),
):
    try:
        return reassessment.get_reassessment(db, user.user_id, enrollment_id)
    except enrollment.EnrollmentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except enrollment.EnrollmentConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except profile_client.ProfileNotFound as error:
        raise HTTPException(status_code=404, detail="Профиль не найден") from error
    except profile_client.ProfileUnavailable as error:
        raise HTTPException(
            status_code=503, detail="Сервис аккредитации недоступен"
        ) from error
    except profile_client.InvalidProfileResponse as error:
        raise HTTPException(
            status_code=502, detail="Сервис аккредитации вернул некорректный профиль"
        ) from error
    except reassessment.InvalidProfileSnapshot as error:
        raise HTTPException(
            status_code=500, detail="Не удалось прочитать снимок профиля"
        ) from error