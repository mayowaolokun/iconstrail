from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field


class SignupRequest(BaseModel):
    organisation_name: str = Field(min_length=2, max_length=200)
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class OrganisationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: str


class SignupResponse(BaseModel):
    organisation: OrganisationOut
    user: UserOut


class TrackCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class TrackUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class TrackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    is_active: bool
    created_at: datetime


AgeBand = Literal["under-8", "8-11", "12-15", "16-18", "adult"]


class LearnerCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=100)
    age_band: AgeBand | None = None


class LearnerUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    age_band: AgeBand | None = None
    is_active: bool | None = None


class LearnerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    display_name: str
    age_band: str | None
    is_active: bool
    joined_at: datetime


class EnrolmentCreate(BaseModel):
    track_id: int


class EnrolmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    learner_id: int
    track_id: int
    status: str
    enrolled_at: datetime


class SessionCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    starts_at: AwareDatetime
    location: str | None = Field(default=None, max_length=200)
    track_id: int | None = None


class SessionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    starts_at: AwareDatetime | None = None
    location: str | None = Field(default=None, max_length=200)
    track_id: int | None = None


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    starts_at: datetime
    location: str | None
    track_id: int | None
    created_at: datetime

    

AttendanceStatus = Literal["present", "late", "absent"]


class CheckInOpenOut(BaseModel):
    check_in_url: str
    expires_at: datetime


class AttendanceMark(BaseModel):
    learner_id: int
    status: AttendanceStatus = "present"


class AttendanceOut(BaseModel):
    id: int
    learner_id: int
    learner_name: str
    status: str
    method: str
    checked_in_at: datetime

    

class CheckInLearner(BaseModel):
    id: int
    display_name: str
    checked_in: bool


class CheckInPage(BaseModel):
    session_title: str
    starts_at: datetime
    learners: list[CheckInLearner]


class CheckInRequest(BaseModel):
    learner_id: int


class CheckInResult(BaseModel):
    learner_name: str
    status: str
    already_checked_in: bool

    

class MilestoneCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)


class MilestoneUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    position: int | None = Field(default=None, ge=1)


class MilestoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    track_id: int
    title: str
    position: int

    

class ProgressCreate(BaseModel):
    milestone_id: int


class ProgressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    learner_id: int
    milestone_id: int
    completed_at: datetime


class MilestoneStatus(BaseModel):
    id: int
    title: str
    position: int
    completed: bool
    completed_at: datetime | None


class TrackProgress(BaseModel):
    track_id: int
    track_name: str
    completed: int
    total: int
    percent: int
    milestones: list[MilestoneStatus]

    

class DashboardSummary(BaseModel):
    total_learners: int
    active_tracks: int
    sessions_held: int
    total_check_ins: int
    milestones_achieved: int
    active_learners_this_month: int
    active_learners_last_month: int
    growth_percent: int | None
    new_learners_this_month: int
    repeat_attendance_percent: int | None

    

class MonthlyPoint(BaseModel):
    month: str
    active_learners: int
    new_learners: int
    check_ins: int
    milestones_achieved: int


class TrackBreakdown(BaseModel):
    track_id: int
    track_name: str
    is_active: bool
    enrolled_learners: int
    milestones: int
    milestones_achieved: int


class DashboardTrends(BaseModel):
    months: list[MonthlyPoint]
    tracks: list[TrackBreakdown]

class InviteCreate(BaseModel):
    email: EmailStr
    role: Literal["admin", "facilitator"]