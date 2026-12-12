"""Impact figures for the dashboard (and, from 10l, the funder report).

Rules:
- cancelled sessions never count, and only sessions that have already started are "held"
- attendance = present + late; attendance rate = (present + late) / (present + late + absent)
- authorised absences are recorded but left out of the rate (see app/attendance.py)
- progress uses active enrolments and active (non-retired) milestones only
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Attendance,
    Certificate,
    Enrolment,
    Learner,
    LearningSession,
    Milestone,
    MilestoneProgress,
    Track,
)
from app.attendance import ATTENDED, COUNTED
from app.templating import UK

MAX_RANGE_DAYS = 731  # two years

PRESETS = {
    "this_month": "This month",
    "last_month": "Last month",
    "last_3": "Last 3 months",
    "last_6": "Last 6 months",
    "last_12": "Last 12 months",
    "this_year": "This year",
    "custom": "Custom range",
}


# ---------- Dates ----------

def uk_today() -> date:
    return datetime.now(timezone.utc).astimezone(UK).date()


def to_utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UK).astimezone(timezone.utc)


def add_months(day: date, months: int) -> date:
    """First day of the month that is `months` away (negative goes back)."""
    index = day.year * 12 + (day.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def resolve_range(preset: str, start: str = "", end: str = "") -> tuple[date, date, str, str | None]:
    """Returns (start, end, preset, error). Both dates are inclusive, in UK time."""
    today = uk_today()
    first_of_month = today.replace(day=1)
    if preset == "custom":
        try:
            s, e = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            return add_months(first_of_month, -2), today, "last_3", "Enter both dates for a custom range."
        if s > e:
            return add_months(first_of_month, -2), today, "last_3", "The start date must be on or before the end date."
        if (e - s).days > MAX_RANGE_DAYS:
            return add_months(first_of_month, -2), today, "last_3", "Choose a range of two years or less."
        return s, e, "custom", None
    if preset == "this_month":
        return first_of_month, today, preset, None
    if preset == "last_month":
        s = add_months(first_of_month, -1)
        return s, first_of_month - timedelta(days=1), preset, None
    if preset == "last_6":
        return add_months(first_of_month, -5), today, preset, None
    if preset == "last_12":
        return add_months(first_of_month, -11), today, preset, None
    if preset == "this_year":
        return date(today.year, 1, 1), today, preset, None
    return add_months(first_of_month, -2), today, "last_3", None


def previous_range(start: date, end: date) -> tuple[date, date]:
    """The period of the same length just before this one."""
    length = end - start
    prev_end = start - timedelta(days=1)
    return prev_end - length, prev_end


def month_keys(start: date, end: date) -> list[str]:
    keys, current = [], start.replace(day=1)
    while current <= end:
        keys.append(current.strftime("%Y-%m"))
        current = add_months(current, 1)
    return keys


def month_label(key: str) -> str:
    return datetime.strptime(key, "%Y-%m").strftime("%b %Y")


def uk_month(value: datetime) -> str:
    return value.astimezone(UK).strftime("%Y-%m")


def percent(part: int, whole: int) -> int | None:
    return round(part / whole * 100) if whole else None


# ---------- The main calculation ----------

def compute(db: Session, organisation_id: int, start: date, end: date, track_ids: list[int] | None = None,
            age_bands: dict | None = None, progress_fn=None) -> dict:
    start_utc, end_utc = to_utc(start), to_utc(end + timedelta(days=1))
    held_until = min(end_utc, datetime.now(timezone.utc))

    # Sessions held in the range
    session_query = select(LearningSession.id, LearningSession.track_id).where(
        LearningSession.organisation_id == organisation_id,
        LearningSession.is_cancelled.is_(False),
        LearningSession.starts_at >= start_utc,
        LearningSession.starts_at < held_until,
    )
    # With courses chosen, every figure covers those courses only; with none, the whole organisation
    track_ids = list(track_ids or [])
    if track_ids:
        session_query = session_query.where(LearningSession.track_id.in_(track_ids))
    sessions = db.execute(session_query).all()
    session_ids = [s.id for s in sessions]
    sessions_by_course = defaultdict(int)
    for s in sessions:
        sessions_by_course[s.track_id] += 1

    # Every mark taken at those sessions
    marks = []
    if session_ids:
        marks = db.execute(
            select(Attendance.learner_id, Attendance.status, LearningSession.starts_at, LearningSession.track_id)
            .join(LearningSession, Attendance.session_id == LearningSession.id)
            .where(Attendance.session_id.in_(session_ids))
        ).all()
    attended = [m for m in marks if m.status in ATTENDED]
    counted = [m for m in marks if m.status in COUNTED]
    active_ids = {m.learner_id for m in attended}
    sessions_per_learner = defaultdict(int)
    for m in attended:
        sessions_per_learner[m.learner_id] += 1
    returning = sum(1 for n in sessions_per_learner.values() if n >= 2)

    # Milestones achieved in the range
    milestone_query = (
        select(MilestoneProgress.learner_id, MilestoneProgress.completed_at, Milestone.track_id)
        .join(Milestone, MilestoneProgress.milestone_id == Milestone.id)
        .join(Track, Milestone.track_id == Track.id)
        .where(
            Track.organisation_id == organisation_id,
            MilestoneProgress.completed_at >= start_utc,
            MilestoneProgress.completed_at < end_utc,
        )
    )
    if track_ids:
        milestone_query = milestone_query.where(Milestone.track_id.in_(track_ids))
    milestones = db.execute(milestone_query).all()

    # New learners (or new enrolments on one course)
    if track_ids:
        joined = db.execute(
            select(Enrolment.learner_id, Enrolment.enrolled_at)
            .join(Learner, Enrolment.learner_id == Learner.id)
            .where(
                Learner.organisation_id == organisation_id,
                Enrolment.track_id.in_(track_ids),
                Enrolment.enrolled_at >= start_utc,
                Enrolment.enrolled_at < end_utc,
            )
        ).all()
    else:
        joined = db.execute(
            select(Learner.id, Learner.joined_at).where(
                Learner.organisation_id == organisation_id,
                Learner.joined_at >= start_utc,
                Learner.joined_at < end_utc,
            )
        ).all()

    # Enrolment outcomes in the range
    outcome_query = (
        select(Enrolment.status, Enrolment.track_id)
        .join(Learner, Enrolment.learner_id == Learner.id)
        .where(
            Learner.organisation_id == organisation_id,
            Enrolment.status.in_(["completed", "transferred", "withdrawn"]),
            Enrolment.ended_at >= start_utc,
            Enrolment.ended_at < end_utc,
        )
    )
    if track_ids:
        outcome_query = outcome_query.where(Enrolment.track_id.in_(track_ids))
    outcome_rows = db.execute(outcome_query).all()
    outcomes = {"completed": 0, "transferred": 0, "withdrawn": 0}
    completions_by_course = defaultdict(int)
    for row in outcome_rows:
        outcomes[row.status] += 1
        if row.status == "completed":
            completions_by_course[row.track_id] += 1

    # Certificates issued in the range (revoked ones don't count)
    cert_query = select(Certificate.track_id).where(
        Certificate.organisation_id == organisation_id,
        Certificate.revoked_at.is_(None),
        Certificate.issued_at >= start_utc,
        Certificate.issued_at < end_utc,
    )
    if track_ids:
        cert_query = cert_query.where(Certificate.track_id.in_(track_ids))
    certificates_by_course = defaultdict(int)
    cert_rows = db.execute(cert_query).all()
    for row in cert_rows:
        certificates_by_course[row.track_id] += 1

    # Month by month
    keys = month_keys(start, end)
    monthly = {k: {"active": set(), "check_ins": 0, "new": 0, "milestones": 0} for k in keys}
    for m in attended:
        k = uk_month(m.starts_at)
        if k in monthly:
            monthly[k]["active"].add(m.learner_id)
            monthly[k]["check_ins"] += 1
    for row in joined:
        k = uk_month(row[1])
        if k in monthly:
            monthly[k]["new"] += 1
    for row in milestones:
        k = uk_month(row.completed_at)
        if k in monthly:
            monthly[k]["milestones"] += 1
    months = [{
        "key": k,
        "label": month_label(k),
        "active": len(v["active"]),
        "check_ins": v["check_ins"],
        "new": v["new"],
        "milestones": v["milestones"],
    } for k, v in monthly.items()]

    present = sum(1 for m in marks if m.status == "present")
    late = sum(1 for m in marks if m.status == "late")
    absent = sum(1 for m in marks if m.status == "absent")
    authorised = sum(1 for m in marks if m.status == "authorised")

    result = {
        "kpis": {
            "active_learners": len(active_ids),
            "sessions_held": len(session_ids),
            "check_ins": len(attended),
            "attendance_rate": percent(len(attended), len(counted)),
            "new_learners": len(joined),
            "milestones": len(milestones),
            "completed": outcomes["completed"],
            "certificates": len(cert_rows),
            "returning_rate": percent(returning, len(active_ids)),
            "present": present, "late": late, "absent": absent, "authorised": authorised,
        },
        "months": months,
        "outcomes": outcomes,
        "bands": [],
        "courses": [],
    }

    # Age bands (only when the caller provides the labels)
    if age_bands is not None:
        learner_bands = {}
        if active_ids:
            learner_bands = dict(db.execute(
                select(Learner.id, Learner.age_band).where(Learner.id.in_(active_ids))
            ).all())
        marks_by_band = defaultdict(lambda: [0, 0])  # [attended, marks counted in the rate]
        band_of_learner = {}
        for m in marks:
            band = learner_bands.get(m.learner_id) if m.learner_id in learner_bands else None
            if m.learner_id not in learner_bands:
                band = db.scalar(select(Learner.age_band).where(Learner.id == m.learner_id)) \
                    if m.learner_id not in band_of_learner else band_of_learner[m.learner_id]
            band_of_learner[m.learner_id] = band
            if m.status not in COUNTED:
                continue
            marks_by_band[band][1] += 1
            if m.status in ATTENDED:
                marks_by_band[band][0] += 1

        progress = progress_fn(db, list(active_ids)) if (progress_fn and active_ids) else {}
        progress_by_band = defaultdict(list)
        for lid, p in progress.items():
            if p["total"]:
                progress_by_band[learner_bands.get(lid)].append(p["percent"])

        learners_by_band = defaultdict(int)
        for lid in active_ids:
            learners_by_band[learner_bands.get(lid)] += 1

        for code, label in [*age_bands.items(), (None, "Not set")]:
            done, total = marks_by_band.get(code, [0, 0])
            values = progress_by_band.get(code, [])
            result["bands"].append({
                "code": code,
                "label": label,
                "learners": learners_by_band.get(code, 0),
                "attendance_rate": percent(done, total),
                "progress": round(sum(values) / len(values)) if values else None,
            })

    # Courses
    course_query = select(Track).where(Track.organisation_id == organisation_id)
    course_query = (course_query.where(Track.id.in_(track_ids)) if track_ids
                    else course_query.where(Track.is_active.is_(True)))
    courses = db.scalars(course_query.order_by(Track.name)).all()
    if courses:
        ids = [c.id for c in courses]
        enrolled = dict(db.execute(
            select(Enrolment.track_id, func.count(Enrolment.id))
            .join(Learner, Enrolment.learner_id == Learner.id)
            .where(Enrolment.track_id.in_(ids), Enrolment.status == "active", Learner.is_active.is_(True))
            .group_by(Enrolment.track_id)
        ).all())
        marks_by_course = defaultdict(lambda: [0, 0])
        for m in marks:
            if m.status not in COUNTED:
                continue
            marks_by_course[m.track_id][1] += 1
            if m.status in ATTENDED:
                marks_by_course[m.track_id][0] += 1
        milestones_by_course = defaultdict(int)
        for row in milestones:
            milestones_by_course[row.track_id] += 1
        for c in courses:
            done, total = marks_by_course.get(c.id, [0, 0])
            result["courses"].append({
                "id": c.id,
                "name": c.name,
                "active_learners": enrolled.get(c.id, 0),
                "sessions": sessions_by_course.get(c.id, 0),
                "check_ins": done,
                "attendance_rate": percent(done, total),
                "milestones": milestones_by_course.get(c.id, 0),
                "completed": completions_by_course.get(c.id, 0),
                "certificates": certificates_by_course.get(c.id, 0),
            })

    return result


def change(current: int | None, previous: int | None, points: bool = False) -> dict | None:
    """How a figure moved compared with the previous period."""
    if current is None or previous is None:
        return None
    if points:  # for percentages, show the difference in percentage points
        diff = current - previous
        return {"direction": "up" if diff > 0 else "down" if diff < 0 else "same", "text": f"{abs(diff)} pts"}
    if previous == 0:
        return {"direction": "up", "text": "new"} if current > 0 else {"direction": "same", "text": "no change"}
    diff = round((current - previous) / previous * 100)
    return {"direction": "up" if diff > 0 else "down" if diff < 0 else "same", "text": f"{abs(diff)}%"}