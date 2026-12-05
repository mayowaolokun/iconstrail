from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

class SignupRequest(BaseModel):
    organisation_name: str = Field(min_length=2, max_length=200)
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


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