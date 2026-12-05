from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_editor
from app.models import LearningSession, User
from app.routers.tracks import get_org_track
from app.schemas import SessionCreate, SessionOut, SessionUpdate

router = APIRouter(prefix="/sessions", tags=["sessions"])


def get_org_session(
    db: Session, session_id: int, organisation_id: int
) -> LearningSession:
    learning_session = db.scalar(
        select(LearningSession).where(
            LearningSession.id == session_id,
            LearningSession.organisation_id == organisation_id,
        )
    )
    if learning_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session not found"
        )
    return learning_session


@router.get("", response_model=list[SessionOut])
def list_sessions(
    track_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = select(LearningSession).where(
        LearningSession.organisation_id == user.organisation_id
    )
    if track_id is not None:
        query = query.where(LearningSession.track_id == track_id)
    return db.scalars(query.order_by(LearningSession.starts_at)).all()


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def create_session(
    data: SessionCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    if data.track_id is not None:
        get_org_track(db, data.track_id, user.organisation_id)

    learning_session = LearningSession(
        organisation_id=user.organisation_id, **data.model_dump()
    )
    db.add(learning_session)
    db.commit()
    db.refresh(learning_session)
    return learning_session


@router.get("/{session_id}", response_model=SessionOut)
def get_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_org_session(db, session_id, user.organisation_id)


@router.patch("/{session_id}", response_model=SessionOut)
def update_session(
    session_id: int,
    data: SessionUpdate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learning_session = get_org_session(db, session_id, user.organisation_id)
    changes = data.model_dump(exclude_unset=True)

    if changes.get("track_id") is not None:
        get_org_track(db, changes["track_id"], user.organisation_id)

    for field, value in changes.items():
        setattr(learning_session, field, value)
    db.commit()
    db.refresh(learning_session)
    return learning_session