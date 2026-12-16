from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SkillReassessment(BaseModel):
    skill: str
    status: Literal[
        "ready",
        "awaiting_retest",
        "no_baseline",
        "no_current_skill",
    ]
    before_level: int | None = None
    after_level: int | None = None
    delta: int | None = None
    reassessed_at: datetime | None = None


class ReassessmentOut(BaseModel):
    enrollment_id: int
    course_id: int
    completed_at: datetime
    skills: list[SkillReassessment]