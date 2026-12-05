from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Attendance, Enrolment, Learner, LearningSession
from app.schemas import CheckInLearner, CheckInPage, CheckInRequest, CheckInResult

router = APIRouter(prefix="/check-in", tags=["check-in"])


def get_open_session(db: Session, token: str) -> LearningSession:
    learning_session = db.scalar(
        select(LearningSession).where(LearningSession.check_in_token == token)
    )
    if (
        learning_session is None
        or learning_session.check_in_expires_at is None
        or learning_session.check_in_expires_at < datetime.now(timezone.utc)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This check-in link is invalid or has expired",
        )
    return learning_session


def eligible_learners(db: Session, learning_session: LearningSession) -> list[Learner]:
    query = select(Learner).where(
        Learner.organisation_id == learning_session.organisation_id,
        Learner.is_active.is_(True),
    )
    if learning_session.track_id is not None:
        query = query.join(Enrolment).where(
            Enrolment.track_id == learning_session.track_id
        )
    return list(db.scalars(query.order_by(Learner.display_name)).all())


@router.get("/{token}", response_model=CheckInPage)
def check_in_page(token: str, db: Session = Depends(get_db)):
    learning_session = get_open_session(db, token)
    checked_in_ids = {a.learner_id for a in learning_session.attendances}

    return CheckInPage(
        session_title=learning_session.title,
        starts_at=learning_session.starts_at,
        learners=[
            CheckInLearner(
                id=learner.id,
                display_name=learner.display_name,
                checked_in=learner.id in checked_in_ids,
            )
            for learner in eligible_learners(db, learning_session)
        ],
    )


@router.post("/{token}", response_model=CheckInResult)
def check_in(token: str, data: CheckInRequest, db: Session = Depends(get_db)):
    learning_session = get_open_session(db, token)

    learner = next(
        (
            learner
            for learner in eligible_learners(db, learning_session)
            if learner.id == data.learner_id
        ),
        None,
    )
    if learner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Learner not found for this session",
        )

    attendance = db.scalar(
        select(Attendance).where(
            Attendance.session_id == learning_session.id,
            Attendance.learner_id == learner.id,
        )
    )
    if attendance is not None:
        return CheckInResult(
            learner_name=learner.display_name,
            status=attendance.status,
            already_checked_in=True,
        )

    attendance = Attendance(
        session_id=learning_session.id,
        learner_id=learner.id,
        status="present",
        method="qr",
    )
    db.add(attendance)
    db.commit()

    return CheckInResult(
        learner_name=learner.display_name,
        status="present",
        already_checked_in=False,
    )