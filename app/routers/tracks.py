from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_editor
from app.models import Track, User
from app.schemas import TrackCreate, TrackOut, TrackUpdate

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