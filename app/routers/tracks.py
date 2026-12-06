from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_editor
from app.models import Milestone, Track, User
from app.schemas import (
    MilestoneCreate,
    MilestoneOut,
    MilestoneUpdate,
    TrackCreate,
    TrackOut,
    TrackUpdate,
)

router = APIRouter(prefix="/tracks", tags=["tracks"])


def get_org_track(db: Session, track_id: int, organisation_id: int) -> Track:
    track = db.scalar(
        select(Track).where(
            Track.id == track_id,
            Track.organisation_id == organisation_id,
        )
    )
    if track is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )
    return track


def get_track_milestone(db: Session, track: Track, milestone_id: int) -> Milestone:
    milestone = db.scalar(
        select(Milestone).where(
            Milestone.id == milestone_id,
            Milestone.track_id == track.id,
        )
    )
    if milestone is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found"
        )
    return milestone


@router.get("", response_model=list[TrackOut])
def list_tracks(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return db.scalars(
        select(Track)
        .where(Track.organisation_id == user.organisation_id)
        .order_by(Track.name)
    ).all()


@router.post("", response_model=TrackOut, status_code=status.HTTP_201_CREATED)
def create_track(
    data: TrackCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    track = Track(organisation_id=user.organisation_id, **data.model_dump())
    db.add(track)
    db.commit()
    db.refresh(track)
    return track


@router.get("/{track_id}", response_model=TrackOut)
def get_track(
    track_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_org_track(db, track_id, user.organisation_id)


@router.patch("/{track_id}", response_model=TrackOut)
def update_track(
    track_id: int,
    data: TrackUpdate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    track = get_org_track(db, track_id, user.organisation_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(track, field, value)
    db.commit()
    db.refresh(track)
    return track


@router.get("/{track_id}/milestones", response_model=list[MilestoneOut])
def list_milestones(
    track_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    track = get_org_track(db, track_id, user.organisation_id)
    return track.milestones


@router.post(
    "/{track_id}/milestones",
    response_model=MilestoneOut,
    status_code=status.HTTP_201_CREATED,
)
def create_milestone(
    track_id: int,
    data: MilestoneCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    track = get_org_track(db, track_id, user.organisation_id)
    highest = db.scalar(
        select(func.max(Milestone.position)).where(Milestone.track_id == track.id)
    )
    milestone = Milestone(
        track_id=track.id,
        title=data.title,
        position=(highest or 0) + 1,
    )
    db.add(milestone)
    db.commit()
    db.refresh(milestone)
    return milestone


@router.patch(
    "/{track_id}/milestones/{milestone_id}", response_model=MilestoneOut
)
def update_milestone(
    track_id: int,
    milestone_id: int,
    data: MilestoneUpdate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    track = get_org_track(db, track_id, user.organisation_id)
    milestone = get_track_milestone(db, track, milestone_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(milestone, field, value)
    db.commit()
    db.refresh(milestone)
    return milestone