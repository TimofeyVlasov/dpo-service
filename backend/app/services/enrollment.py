from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Course, Enrollment, Recommendation, RecommendationItem
from app.schemas.enrollment import EnrollmentStatus

NEXT_STATUS = {
    "enrolled": "in_progress",
    "in_progress": "completed",
}


class EnrollmentNotFound(Exception):
    """Запись или курс в собственной рекомендации не найден."""


class EnrollmentConflict(Exception):
    """Запись либо изменение статуса нарушает правило."""


def create_enrollment(
    db: Session,
    user_id: str,
    recommendation_id: int,
    course_id: int,
) -> Enrollment:
    item_id = db.scalar(
        select(RecommendationItem.id)
        .join(Recommendation, Recommendation.id == RecommendationItem.recommendation_id)
        .where(
            Recommendation.id == recommendation_id,
            Recommendation.user_id == user_id,
            RecommendationItem.course_id == course_id,
        )
        .limit(1)
    )

    if item_id is None:
        raise EnrollmentNotFound("Курс в вашей рекомендации не найден")

    course = db.get(Course, course_id, with_for_update=True)
    if course is None or course.status != "published":
        raise EnrollmentConflict("На этот курс сейчас нельзя записаться")

    enrollment = Enrollment(
        user_id=user_id,
        recommendation_id=recommendation_id,
        course_id=course_id,
        status="enrolled",
    )
    db.add(enrollment)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = db.scalar(
            select(Enrollment.id).where(
                Enrollment.user_id == user_id,
                Enrollment.course_id == course_id,
            )
        )
        if duplicate is not None:
            raise EnrollmentConflict("Вы уже записаны на этот курс")
        raise

    db.refresh(enrollment)
    return enrollment


def list_enrollments(db: Session, user_id: str) -> list[Enrollment]:
    return list(
        db.scalars(
            select(Enrollment)
            .where(Enrollment.user_id == user_id)
            .order_by(Enrollment.id.desc())
        )
    )


def update_status(
    db: Session,
    user_id: str,
    enrollment_id: int,
    status: EnrollmentStatus,
) -> Enrollment:
    enrollment = db.scalar(
        select(Enrollment)
        .where(Enrollment.id == enrollment_id, Enrollment.user_id == user_id)
        .with_for_update()
    )
    if enrollment is None:
        raise EnrollmentNotFound("Запись на курс не найдена")

    if status == enrollment.status:
        return enrollment

    if NEXT_STATUS.get(enrollment.status) != status:
        raise EnrollmentConflict("Этот переход между статусами недоступен")

    now = datetime.now(timezone.utc)
    enrollment.status = status
    if status == "in_progress":
        enrollment.started_at = now
    else:
        enrollment.completed_at = now

    db.commit()
    db.refresh(enrollment)
    return enrollment