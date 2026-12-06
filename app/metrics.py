from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session


from app.models import (
    Attendance,
    Enrolment,
    Learner,
    LearningSession,
    Milestone,
    MilestoneProgress,
    Track,
)


ATTENDED = Attendance.status.in_(("present", "late"))


def month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def add_months(moment: datetime, months: int) -> datetime:
    years, month_index = divmod(moment.month - 1 + months, 12)
    return moment.replace(year=moment.year + years, month=month_index + 1)


def growth_percent(current: int, previous: int) -> int | None:
    if previous == 0:
        return None
    return round((current - previous) / previous * 100)


def active_learners(
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> int:
    return (
        db.scalar(
            select(func.count(func.distinct(Attendance.learner_id)))
            .select_from(Attendance)
            .join(LearningSession, Attendance.session_id == LearningSession.id)
            .where(
                LearningSession.organisation_id == organisation_id,
                LearningSession.starts_at >= start,
                LearningSession.starts_at < end,
                ATTENDED,
            )
        )
        or 0
    )


def new_learners(
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> int:
    first_seen = (
        select(
            Attendance.learner_id,
            func.min(LearningSession.starts_at).label("first_at"),
        )
        .join(LearningSession, Attendance.session_id == LearningSession.id)
        .where(LearningSession.organisation_id == organisation_id, ATTENDED)
        .group_by(Attendance.learner_id)
        .subquery()
    )
    return (
        db.scalar(
            select(func.count())
            .select_from(first_seen)
            .where(first_seen.c.first_at >= start, first_seen.c.first_at < end)
        )
        or 0
    )


def repeat_attendance_percent(
    db: Session, organisation_id: int, since: datetime
) -> int | None:
    visits = (
        select(Attendance.learner_id, func.count().label("visits"))
        .join(LearningSession, Attendance.session_id == LearningSession.id)
        .where(
            LearningSession.organisation_id == organisation_id,
            LearningSession.starts_at >= since,
            ATTENDED,
        )
        .group_by(Attendance.learner_id)
        .subquery()
    )
    attended = db.scalar(select(func.count()).select_from(visits)) or 0
    repeat = (
        db.scalar(
            select(func.count()).select_from(visits).where(visits.c.visits >= 2)
        )
        or 0
    )
    return round(repeat / attended * 100) if attended else None


def summary(db: Session, organisation_id: int) -> dict:
    now = datetime.now(timezone.utc)
    this_month = month_start(now)
    next_month = add_months(this_month, 1)
    last_month = add_months(this_month, -1)

    active_now = active_learners(db, organisation_id, this_month, next_month)
    active_before = active_learners(db, organisation_id, last_month, this_month)

    return {
        "total_learners": db.scalar(
            select(func.count())
            .select_from(Learner)
            .where(
                Learner.organisation_id == organisation_id,
                Learner.is_active.is_(True),
            )
        )
        or 0,
        "active_tracks": db.scalar(
            select(func.count())
            .select_from(Track)
            .where(
                Track.organisation_id == organisation_id,
                Track.is_active.is_(True),
            )
        )
        or 0,
        "sessions_held": db.scalar(
            select(func.count())
            .select_from(LearningSession)
            .where(
                LearningSession.organisation_id == organisation_id,
                LearningSession.starts_at <= now,
            )
        )
        or 0,
        "total_check_ins": db.scalar(
            select(func.count())
            .select_from(Attendance)
            .join(LearningSession, Attendance.session_id == LearningSession.id)
            .where(LearningSession.organisation_id == organisation_id, ATTENDED)
        )
        or 0,
        "milestones_achieved": db.scalar(
            select(func.count())
            .select_from(MilestoneProgress)
            .join(Milestone, MilestoneProgress.milestone_id == Milestone.id)
            .join(Track, Milestone.track_id == Track.id)
            .where(Track.organisation_id == organisation_id)
        )
        or 0,
        "active_learners_this_month": active_now,
        "active_learners_last_month": active_before,
        "growth_percent": growth_percent(active_now, active_before),
        "new_learners_this_month": new_learners(
            db, organisation_id, this_month, next_month
        ),
        "repeat_attendance_percent": repeat_attendance_percent(
            db, organisation_id, now - timedelta(days=90)
        ),
    }



def check_ins(db: Session, organisation_id: int, start: datetime, end: datetime) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Attendance)
            .join(LearningSession, Attendance.session_id == LearningSession.id)
            .where(
                LearningSession.organisation_id == organisation_id,
                LearningSession.starts_at >= start,
                LearningSession.starts_at < end,
                ATTENDED,
            )
        )
        or 0
    )


def monthly_trends(db: Session, organisation_id: int, months: int) -> list[dict]:
    first_month = add_months(month_start(datetime.now(timezone.utc)), -(months - 1))
    points = []
    for offset in range(months):
        start = add_months(first_month, offset)
        end = add_months(start, 1)
        points.append(
            {
                "month": start.strftime("%Y-%m"),
                "active_learners": active_learners(db, organisation_id, start, end),
                "new_learners": new_learners(db, organisation_id, start, end),
                "check_ins": check_ins(db, organisation_id, start, end),
            }
        )
    return points


def track_breakdown(db: Session, organisation_id: int) -> list[dict]:
    enrolled = dict(
        db.execute(
            select(Enrolment.track_id, func.count())
            .select_from(Enrolment)
            .join(Track, Enrolment.track_id == Track.id)
            .where(
                Track.organisation_id == organisation_id,
                Enrolment.status == "active",
            )
            .group_by(Enrolment.track_id)
        ).all()
    )
    achieved = dict(
        db.execute(
            select(Milestone.track_id, func.count())
            .select_from(MilestoneProgress)
            .join(Milestone, MilestoneProgress.milestone_id == Milestone.id)
            .join(Track, Milestone.track_id == Track.id)
            .where(Track.organisation_id == organisation_id)
            .group_by(Milestone.track_id)
        ).all()
    )
    tracks = db.scalars(
        select(Track)
        .where(Track.organisation_id == organisation_id)
        .order_by(Track.name)
    ).all()

    return [
        {
            "track_id": track.id,
            "track_name": track.name,
            "is_active": track.is_active,
            "enrolled_learners": enrolled.get(track.id, 0),
            "milestones": len(track.milestones),
            "milestones_achieved": achieved.get(track.id, 0),
        }
        for track in tracks
    ]