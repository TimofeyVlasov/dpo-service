from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CourseCompetency, Enrollment, Recommendation
from app.schemas.profile import Profile
from app.schemas.reassessment import ReassessmentOut, SkillReassessment
from app.services import profile_client
from app.services.enrollment import EnrollmentConflict, EnrollmentNotFound


class InvalidProfileSnapshot(Exception):
    """Сохранённый снимок подбора невозможно прочитать."""


def to_utc(value: datetime) -> datetime:
    # SQLite в тестах может вернуть дату без часового пояса.
    # Даты завершения курсов мы записываем в UTC.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_reassessment(
    db: Session,
    user_id: str,
    enrollment_id: int,
) -> ReassessmentOut:
    row = db.execute(
        select(Enrollment, Recommendation.profile_snapshot)
        .join(Recommendation, Recommendation.id == Enrollment.recommendation_id)
        .where(Enrollment.id == enrollment_id, Enrollment.user_id == user_id)
    ).one_or_none()

    if row is None:
        raise EnrollmentNotFound("Запись на курс не найдена")

    record, snapshot = row
    if record.status != "completed" or record.completed_at is None:
        raise EnrollmentConflict("Переоценка доступна после завершения курса")

    try:
        before_profile = Profile.model_validate(snapshot)
    except ValidationError as error:
        raise InvalidProfileSnapshot from error

    codes = list(
        db.scalars(
            select(CourseCompetency.skill_code)
            .where(CourseCompetency.course_id == record.course_id)
            .order_by(CourseCompetency.skill_code)
        )
    )

    completed_at = to_utc(record.completed_at)
    result = ReassessmentOut(
        enrollment_id=record.id,
        course_id=record.course_id,
        completed_at=completed_at,
        skills=[],
    )
    if not codes:
        return result

    before_by_code = {item.skill: item.level for item in before_profile.skills}
    current_profile = profile_client.get_profile(user_id)

    current_by_code = {}
    if current_profile.direction == before_profile.direction:
        current_by_code = {item.skill: item for item in current_profile.skills}

    for code in codes:
        before = before_by_code.get(code)
        current = current_by_code.get(code)

        if before is None:
            item = SkillReassessment(skill=code, status="no_baseline")
        elif current is None:
            item = SkillReassessment(
                skill=code, status="no_current_skill", before_level=before
            )
        elif (
            current.latest_finished_at is None
            or current.latest_finished_at <= completed_at
        ):
            item = SkillReassessment(
                skill=code, status="awaiting_retest", before_level=before
            )
        else:
            item = SkillReassessment(
                skill=code,
                status="ready",
                before_level=before,
                after_level=current.level,
                delta=current.level - before,
                reassessed_at=to_utc(current.latest_finished_at),
            )

        result.skills.append(item)

    return result