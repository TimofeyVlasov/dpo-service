from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EnrollmentStatus = Literal["enrolled", "in_progress", "completed"]


class EnrollmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: int = Field(gt=0)
    course_id: int = Field(gt=0)


class EnrollmentStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: EnrollmentStatus


class EnrollmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    recommendation_id: int
    course_id: int
    status: EnrollmentStatus
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None