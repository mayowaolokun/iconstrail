import secrets
import io
import qrcode
import qrcode.image.svg


from datetime import datetime, timedelta, timezone
from fastapi import Response

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user, require_editor
from app.models import Attendance, LearningSession, User
from app.routers.learners import get_org_learner
from app.routers.tracks import get_org_track
from app.schemas import (
    AttendanceMark,
    AttendanceOut,
    CheckInOpenOut,
    SessionCreate,
    SessionOut,
    SessionUpdate,
)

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


def attendance_out(attendance: Attendance) -> AttendanceOut:
    return AttendanceOut(
        id=attendance.id,
        learner_id=attendance.learner_id,
        learner_name=attendance.learner.display_name,
        status=attendance.status,
        method=attendance.method,
        checked_in_at=attendance.checked_in_at,
    )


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


@router.post("/{session_id}/check-in/open", response_model=CheckInOpenOut)
def open_check_in(
    session_id: int,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learning_session = get_org_session(db, session_id, user.organisation_id)
    learning_session.check_in_token = secrets.token_urlsafe(24)
    learning_session.check_in_expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=learning_session.organisation.check_in_minutes
    )
    db.commit()

    return CheckInOpenOut(
        check_in_url=f"{settings.base_url}/check-in/{learning_session.check_in_token}",
        expires_at=learning_session.check_in_expires_at,
    )


@router.post(
    "/{session_id}/check-in/close", status_code=status.HTTP_204_NO_CONTENT
)
def close_check_in(
    session_id: int,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learning_session = get_org_session(db, session_id, user.organisation_id)
    learning_session.check_in_token = None
    learning_session.check_in_expires_at = None
    db.commit()


@router.get("/{session_id}/attendance", response_model=list[AttendanceOut])
def list_attendance(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    learning_session = get_org_session(db, session_id, user.organisation_id)
    return [attendance_out(a) for a in learning_session.attendances]


@router.post("/{session_id}/attendance", response_model=AttendanceOut)
def mark_attendance(
    session_id: int,
    data: AttendanceMark,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learning_session = get_org_session(db, session_id, user.organisation_id)
    learner = get_org_learner(db, data.learner_id, user.organisation_id)

    attendance = db.scalar(
        select(Attendance).where(
            Attendance.session_id == learning_session.id,
            Attendance.learner_id == learner.id,
        )
    )
    if attendance is None:
        attendance = Attendance(
            session_id=learning_session.id,
            learner_id=learner.id,
            status=data.status,
            method="facilitator",
        )
        db.add(attendance)
    else:
        attendance.status = data.status
        attendance.method = "facilitator"

    db.commit()
    db.refresh(attendance)
    return attendance_out(attendance)



@router.get("/{session_id}/check-in/qr")
def check_in_qr(
    session_id: int,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learning_session = get_org_session(db, session_id, user.organisation_id)

    if (
        learning_session.check_in_token is None
        or learning_session.check_in_expires_at is None
        or learning_session.check_in_expires_at < datetime.now(timezone.utc)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Check-in is not open for this session",
        )

    url = f"{settings.base_url}/check-in/{learning_session.check_in_token}"
    image = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage)

    buffer = io.BytesIO()
    image.save(buffer)
    return Response(content=buffer.getvalue(), media_type="image/svg+xml")

