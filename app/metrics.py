from datetime import date, datetime, time, timedelta, timezone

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
MAX_RANGE_DAYS = 731


def month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def add_months(moment: datetime, months: int) -> datetime:
    years, month_index = divmod(moment.month - 1 + months, 12)
    return moment.replace(year=moment.year + years, month=month_index + 1)


def growth_percent(current: int, previous: int) -> int | None:
    if previous == 0:
        return None
    return round((current - previous) / previous * 100)


def resolve_period(
    start_date: date | None, end_date: date | None, default_months: int
) -> tuple[datetime, datetime]:
    today = datetime.now(timezone.utc).date()
    end_date = end_date or today
    if start_date is None:
        end_month = datetime(end_date.year, end_date.month, 1, tzinfo=timezone.utc)
        start_date = add_months(end_month, -(default_months - 1)).date()

    if start_date > end_date:
        raise ValueError("The start date must be on or before the end date")

    start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=timezone.utc)

    if (end - start).days > MAX_RANGE_DAYS:
        raise ValueError("The date range cannot be longer than two years")

    return start, end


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
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> int | None:
    visits = (
        select(Attendance.learner_id, func.count().label("visits"))
        .join(LearningSession, Attendance.session_id == LearningSession.id)
        .where(
            LearningSession.organisation_id == organisation_id,
            LearningSession.starts_at >= start,
            LearningSession.starts_at < end,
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


def milestones_achieved(
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(MilestoneProgress)
            .join(Milestone, MilestoneProgress.milestone_id == Milestone.id)
            .join(Track, Milestone.track_id == Track.id)
            .where(
                Track.organisation_id == organisation_id,
                MilestoneProgress.completed_at >= start,
                MilestoneProgress.completed_at < end,
            )
        )
        or 0
    )


def sessions_held(
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> int:
    now = datetime.now(timezone.utc)
    return (
        db.scalar(
            select(func.count())
            .select_from(LearningSession)
            .where(
                LearningSession.organisation_id == organisation_id,
                LearningSession.starts_at >= start,
                LearningSession.starts_at < min(end, now),
            )
        )
        or 0
    )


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
            db, organisation_id, now - timedelta(days=90), now + timedelta(days=1)
        ),
    }


def monthly_trends(
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> list[dict]:
    points = []
    cursor = month_start(start)
    while cursor < end:
        next_month = add_months(cursor, 1)
        bucket_start = max(cursor, start)
        bucket_end = min(next_month, end)
        points.append(
            {
                "month": cursor.strftime("%Y-%m"),
                "active_learners": active_learners(
                    db, organisation_id, bucket_start, bucket_end
                ),
                "new_learners": new_learners(
                    db, organisation_id, bucket_start, bucket_end
                ),
                "check_ins": check_ins(db, organisation_id, bucket_start, bucket_end),
                "milestones_achieved": milestones_achieved(
                    db, organisation_id, bucket_start, bucket_end
                ),
            }
        )
        cursor = next_month
    return points


def track_breakdown(
    db: Session,
    organisation_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict]:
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

    achieved_query = (
        select(Milestone.track_id, func.count())
        .select_from(MilestoneProgress)
        .join(Milestone, MilestoneProgress.milestone_id == Milestone.id)
        .join(Track, Milestone.track_id == Track.id)
        .where(Track.organisation_id == organisation_id)
    )
    if start is not None and end is not None:
        achieved_query = achieved_query.where(
            MilestoneProgress.completed_at >= start,
            MilestoneProgress.completed_at < end,
        )
    achieved = dict(db.execute(achieved_query.group_by(Milestone.track_id)).all())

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


def report_figures(
    db: Session, organisation_id: int, start: datetime, end: datetime
) -> dict:
    return {
        "period_start": start,
        "period_end": end - timedelta(days=1),
        "learners_reached": active_learners(db, organisation_id, start, end),
        "new_learners": new_learners(db, organisation_id, start, end),
        "sessions_held": sessions_held(db, organisation_id, start, end),
        "check_ins": check_ins(db, organisation_id, start, end),
        "milestones_achieved": milestones_achieved(db, organisation_id, start, end),
        "repeat_attendance_percent": repeat_attendance_percent(
            db, organisation_id, start, end
        ),
    }