from pydantic import BaseModel

from app.schemas.enrollment import EnrollmentOut


class HREnrollmentItem(EnrollmentOut):
    user_id: str
    course_title: str


class HREnrollmentReport(BaseModel):
    items: list[HREnrollmentItem]
    total: int