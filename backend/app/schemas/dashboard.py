from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class Count(BaseModel):
    label: str
    count: int


class ActivityDay(BaseModel):
    date: date
    discovered: int
    submitted: int


class AnalyticsRead(BaseModel):
    start: date
    end: date
    discovered: int
    eligible: int
    candidate_shortlisted: int
    submitted: int
    recruiter_responses: int
    assessments: int
    interviews: int
    rejections: int
    offers: int
    response_rate: float | None
    interview_conversion_rate: float | None
    by_role: list[Count]
    by_source: list[Count]
    activity: list[ActivityDay]


class CalendarEvent(BaseModel):
    application_id: str
    kind: Literal["interview", "follow_up"]
    when: datetime
    title: str
    company: str
    note: str | None = None


class BackgroundStatus(BaseModel):
    name: str
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
