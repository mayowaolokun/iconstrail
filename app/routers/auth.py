import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Organisation, User
from app.schemas import (
    LoginRequest,
    OrganisationOut,
    SignupRequest,
    SignupResponse,
    UserOut,
)
from app.security import hash_password, session_fingerprint, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def make_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "organisation"


def unique_slug(db: Session, name: str) -> str:
    base = make_slug(name)
    slug = base
    counter = 2
    while db.scalar(select(Organisation.id).where(Organisation.slug == slug)):
        slug = f"{base}-{counter}"
        counter += 1
    return slug


@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(data: SignupRequest, db: Session = Depends(get_db)):
    email = data.email.lower()

    existing = db.scalar(select(User.id).where(User.email == email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    organisation = Organisation(
        name=data.organisation_name,
        slug=unique_slug(db, data.organisation_name),
    )
    user = User(
        organisation=organisation,
        email=email,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        role="admin",
    )

    db.add_all([organisation, user])
    db.commit()
    db.refresh(organisation)
    db.refresh(user)

    return SignupResponse(
        organisation=OrganisationOut.model_validate(organisation),
        user=UserOut.model_validate(user),
    )


@router.post("/login", response_model=UserOut)
def login(data: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))

    if (
        user is None
        or not user.is_active
        or not verify_password(data.password, user.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    request.session.clear()
    request.session["user_id"] = user.id
    # Same fingerprint as the web sign-in, so a password change signs out API sessions too
    request.session["pw"] = session_fingerprint(user.hashed_password)
    return UserOut.model_validate(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request):
    request.session.clear()


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)