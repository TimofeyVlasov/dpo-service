from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.course import Course
from app.models.enrollment import Enrollment
from app.schemas.enrollment import EnrollmentStatus
from app.schemas.hr_report import HREnrollmentItem, HREnrollmentReport


def list_enrollments(
    db: Session,
    *,
    user_id: str | None,
    course_id: int | None,
    status: EnrollmentStatus | None,
    limit: int,
    offset: int,
) -> HREnrollmentReport:
    filters = []
    if user_id is not None:
        filters.append(Enrollment.user_id == user_id)
    if course_id is not None:
        filters.append(Enrollment.course_id == course_id)
    if status is not None:
        filters.append(Enrollment.status == status)

    total = db.execute(
        select(func.count()).select_from(Enrollment).where(*filters)
    ).scalar_one()

    rows = db.execute(
        select(Enrollment, Course.title)
        .join(Course, Course.id == Enrollment.course_id)
        .where(*filters)
        .order_by(Enrollment.created_at.desc(), Enrollment.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    items = [
        HREnrollmentItem(
            id=record.id,
            user_id=record.user_id,
            recommendation_id=record.recommendation_id,
            course_id=record.course_id,
            course_title=title,
            status=record.status,
            created_at=record.created_at,
            started_at=record.started_at,
            completed_at=record.completed_at,
        )
        for record, title in rows
    ]

    return HREnrollmentReport(items=items, total=total)