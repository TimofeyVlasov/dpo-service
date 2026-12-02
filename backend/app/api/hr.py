from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.access import require_hr
from app.core.database import get_db
from app.schemas.enrollment import EnrollmentStatus
from app.schemas.hr_report import HREnrollmentReport
from app.services import hr_report

router = APIRouter(prefix="/hr", tags=["hr"])


@router.get(
    "/enrollments",
    response_model=HREnrollmentReport,
    dependencies=[Depends(require_hr)],
)
def list_enrollments(
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    course_id: Annotated[int | None, Query(gt=0)] = None,
    status: EnrollmentStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HREnrollmentReport:
    return hr_report.list_enrollments(
        db,
        user_id=user_id,
        course_id=course_id,
        status=status,
        limit=limit,
        offset=offset,
    )