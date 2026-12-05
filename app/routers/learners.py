from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_editor
from app.models import Enrolment, Learner, User
from app.routers.tracks import get_org_track
from app.schemas import (
    EnrolmentCreate,
    EnrolmentOut,
    LearnerCreate,
    LearnerOut,
    LearnerUpdate,
)

router = APIRouter(prefix="/learners", tags=["learners"])


def get_org_learner(db: Session, learner_id: int, organisation_id: int) -> Learner:
    learner = db.scalar(
        select(Learner).where(
            Learner.id == learner_id,
            Learner.organisation_id == organisation_id,
        )
    )
    if learner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Learner not found"
        )
    return learner


@router.get("", response_model=list[LearnerOut])
def list_learners(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return db.scalars(
        select(Learner)
        .where(Learner.organisation_id == user.organisation_id)
        .order_by(Learner.display_name)
    ).all()


@router.post("", response_model=LearnerOut, status_code=status.HTTP_201_CREATED)
def create_learner(
    data: LearnerCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = Learner(organisation_id=user.organisation_id, **data.model_dump())
    db.add(learner)
    db.commit()
    db.refresh(learner)
    return learner


@router.get("/{learner_id}", response_model=LearnerOut)
def get_learner(
    learner_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_org_learner(db, learner_id, user.organisation_id)


@router.patch("/{learner_id}", response_model=LearnerOut)
def update_learner(
    learner_id: int,
    data: LearnerUpdate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(learner, field, value)
    db.commit()
    db.refresh(learner)
    return learner


@router.get("/{learner_id}/enrolments", response_model=list[EnrolmentOut])
def list_enrolments(
    learner_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    return learner.enrolments


@router.post(
    "/{learner_id}/enrolments",
    response_model=EnrolmentOut,
    status_code=status.HTTP_201_CREATED,
)
def enrol_learner(
    learner_id: int,
    data: EnrolmentCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    track = get_org_track(db, data.track_id, user.organisation_id)

    existing = db.scalar(
        select(Enrolment.id).where(
            Enrolment.learner_id == learner.id,
            Enrolment.track_id == track.id,
        )
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Learner is already enrolled on this track",
        )

    enrolment = Enrolment(learner_id=learner.id, track_id=track.id)
    db.add(enrolment)
    db.commit()
    db.refresh(enrolment)
    return enrolment