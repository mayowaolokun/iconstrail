"""Attendance rules, in one place.

The register, the impact dashboard, the Attendance page, the learner record and the
family area all use these definitions, so a learner's rate is the same everywhere.

Rules:
- attended = present or late
- an authorised absence (illness, an appointment) is recorded but left out of the rate
- attendance rate = attended / (present + late + absent)
- a learner with no mark is "not marked" and is never counted in the rate
- cancelled sessions never count, and only sessions that have already started are "held"
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Attendance, Enrolment, Learner, LearningSession, Track
from app.templating import UK

# Full names, in the order they appear on the register
STATUSES = {
    "present": "Present",
    "late": "Late",
    "absent": "Absent",
    "authorised": "Authorised absence",
}
# Shorter wording for the register buttons
BUTTON_LABELS = {
    "present": "Present",
    "late": "Late",
    "absent": "Absent",
    "authorised": "Authorised",
}
# Codes for the attendance grid and printed registers
CODES = {"present": "P", "late": "L", "absent": "A", "authorised": "AA"}

ATTENDED = ("present", "late")
COUNTED = ("present", "late", "absent")  # authorised absences are left out of the rate

MAX_COLUMNS = 40     # sessions shown in the grid; totals still cover the whole period
MAX_LEARNERS = 1000  # safety limit for very large organisations


def rate(attended: int, counted: int) -> int | None:
    return round(attended / counted * 100) if counted else None


def tally(statuses) -> dict:
    """Counts for a list of statuses, with the attended total and the rate."""
    counts = {key: 0 for key in STATUSES}
    for status in statuses:
        if status in counts:
            counts[status] += 1
    attended = counts["present"] + counts["late"]
    counted = attended + counts["absent"]
    return {**counts, "attended": attended, "counted": counted, "rate": rate(attended, counted)}


# ---------- The attendance grid ----------

def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UK).astimezone(timezone.utc)


@dataclass
class LearnerRow:
    learner: Learner
    cells: dict = field(default_factory=dict)  # session id -> status, "unmarked", or missing (not expected)
    counts: dict = field(default_factory=dict)
    unmarked: int = 0
    expected: int = 0
    last_status: str | None = None


def overview(
    db: Session,
    organisation_id: int,
    start: date,
    end: date,
    track_ids: list[int] | None = None,
    age_codes: list[str] | None = None,
) -> dict:
    """Every learner against every session held in the period, with totals.

    A learner is expected at a session when they were enrolled on its course at the time
    (or, for a session with no course, when they were an active learner). Anyone marked
    is always shown, even if they have since left the course.
    """
    start_utc = _utc(start)
    end_utc = min(_utc(end + timedelta(days=1)), datetime.now(timezone.utc))

    query = select(LearningSession).where(
        LearningSession.organisation_id == organisation_id,
        LearningSession.is_cancelled.is_(False),
        LearningSession.starts_at >= start_utc,
        LearningSession.starts_at < end_utc,
    )
    if track_ids:
        query = query.where(LearningSession.track_id.in_(track_ids))
    sessions = list(db.scalars(query.order_by(LearningSession.starts_at)).all())
    session_ids = [s.id for s in sessions]

    marks: dict[tuple[int, int], str] = {}
    if session_ids:
        for session_id, learner_id, status in db.execute(
            select(Attendance.session_id, Attendance.learner_id, Attendance.status)
            .where(Attendance.session_id.in_(session_ids))
        ).all():
            marks[(session_id, learner_id)] = status

    # Who was expected: enrolments that covered each session's date
    course_ids = {s.track_id for s in sessions if s.track_id is not None}
    enrolments = defaultdict(list)  # track id -> [(learner id, from, until)]
    if course_ids:
        for learner_id, track_id, enrolled_at, ended_at in db.execute(
            select(Enrolment.learner_id, Enrolment.track_id, Enrolment.enrolled_at, Enrolment.ended_at)
            .join(Learner, Enrolment.learner_id == Learner.id)
            .where(
                Enrolment.track_id.in_(course_ids),
                Learner.organisation_id == organisation_id,
                Learner.is_active.is_(True),
            )
        ).all():
            enrolments[track_id].append((learner_id, enrolled_at, ended_at))
    everyone = []
    if any(s.track_id is None for s in sessions):
        everyone = db.execute(
            select(Learner.id, Learner.joined_at).where(
                Learner.organisation_id == organisation_id, Learner.is_active.is_(True)
            )
        ).all()

    expected: dict[int, set[int]] = {}
    for s in sessions:
        day_end = _utc(s.starts_at.astimezone(UK).date() + timedelta(days=1))
        if s.track_id is None:
            expected[s.id] = {lid for lid, joined in everyone if joined is None or joined < day_end}
        else:
            expected[s.id] = {
                lid for lid, since, until in enrolments.get(s.track_id, [])
                if since < day_end and (until is None or until > s.starts_at)
            }

    learner_ids = {lid for (_, lid) in marks}
    for ids in expected.values():
        learner_ids |= ids
    learners = []
    if learner_ids:
        lq = select(Learner).where(Learner.organisation_id == organisation_id, Learner.id.in_(learner_ids))
        if age_codes:
            wanted = [c for c in age_codes if c != "none"]
            conditions = [Learner.age_band.in_(wanted)] if wanted else []
            if "none" in age_codes:
                conditions.append(Learner.age_band.is_(None))
            lq = lq.where(or_(*conditions))
        learners = list(db.scalars(lq.order_by(Learner.display_name).limit(MAX_LEARNERS)).all())

    rows = []
    all_statuses = []
    per_session_marks = {s.id: [] for s in sessions}
    per_session = {s.id: {"expected": 0, "unmarked": 0} for s in sessions}
    for learner in learners:
        row = LearnerRow(learner=learner)
        statuses = []
        for s in sessions:
            status = marks.get((s.id, learner.id))
            if status:
                row.cells[s.id] = status
                statuses.append(status)
                row.last_status = status
                per_session_marks[s.id].append(status)
            elif learner.id in expected[s.id]:
                row.cells[s.id] = "unmarked"
                row.unmarked += 1
                per_session[s.id]["unmarked"] += 1
            if s.id in row.cells:
                row.expected += 1
                per_session[s.id]["expected"] += 1
        row.counts = tally(statuses)
        all_statuses.extend(statuses)
        rows.append(row)
    for sid, statuses in per_session_marks.items():
        per_session[sid].update(tally(statuses))

    totals = tally(all_statuses)
    unmarked = sum(r.unmarked for r in rows)
    incomplete = sum(1 for v in per_session.values() if v["unmarked"])
    return {
        "sessions": sessions,
        "columns": sessions[-MAX_COLUMNS:],
        "rows": rows,
        "per_session": per_session,
        "totals": totals,
        "summary": {
            "sessions": len(sessions),
            "learners": len(rows),
            "rate": totals["rate"],
            "average": round(totals["attended"] / len(sessions), 1) if sessions else None,
            "unmarked": unmarked,
            "incomplete_sessions": incomplete,
        },
        "truncated_learners": len(learners) >= MAX_LEARNERS,
    }


def course_names(db: Session, track_ids) -> dict[int, str]:
    ids = [t for t in track_ids if t is not None]
    if not ids:
        return {}
    return dict(db.execute(select(Track.id, Track.name).where(Track.id.in_(ids))).all())


# ---------- Trends and who needs attention ----------

MIN_MARKS_FOR_RATE = 3  # a rate from one or two marks isn't a fair reason to flag someone


def needs_attention(data: dict, rate_below: int, missed_in_row: int) -> list[dict]:
    """Learners who may need a call: a low rate, or several absences in a row (latest first).
    Authorised absences and sessions not marked are skipped, so they neither count nor break a run."""
    sessions = data["sessions"]
    flagged = []
    for row in data["rows"]:
        run, last_seen, last_seen_at = 0, None, None
        for s in sessions:
            status = row.cells.get(s.id)
            if status in ATTENDED:
                last_seen, last_seen_at = s, s.starts_at
        for s in reversed(sessions):
            status = row.cells.get(s.id)
            if status == "absent":
                run += 1
            elif status in ATTENDED:
                break
        c = row.counts
        reasons = []
        if run >= missed_in_row:
            reasons.append(f"Absent {run} sessions in a row")
        if c["rate"] is not None and c["counted"] >= MIN_MARKS_FOR_RATE and c["rate"] < rate_below:
            reasons.append(f"Attendance {c['rate']}%, below {rate_below}%")
        if reasons:
            flagged.append({"row": row, "reasons": reasons, "run": run, "rate": c["rate"],
                            "last_seen": last_seen, "last_seen_at": last_seen_at})
    flagged.sort(key=lambda f: (-f["run"], f["rate"] if f["rate"] is not None else 101, f["row"].learner.display_name.lower()))
    return flagged


def weekly(data: dict) -> list[dict]:
    """Attendance week by week (weeks start on Monday, UK time)."""
    weeks: dict = {}
    for s in data["sessions"]:
        day = s.starts_at.astimezone(UK).date()
        monday = day - timedelta(days=day.weekday())
        w = weeks.setdefault(monday, {"week": monday, "sessions": 0, "attended": 0, "counted": 0, "unmarked": 0})
        p = data["per_session"][s.id]
        w["sessions"] += 1
        w["attended"] += p["attended"]
        w["counted"] += p["counted"]
        w["unmarked"] += p["unmarked"]
    out = []
    for monday in sorted(weeks):
        w = weeks[monday]
        w["rate"] = rate(w["attended"], w["counted"])
        w["label"] = f"{monday.day} {monday:%b}"
        out.append(w)
    return out


def by_group(data: dict, key_fn, labels: dict, order: list | None = None) -> list[dict]:
    """Attendance split by any grouping of marks, such as class or age band."""
    groups: dict = {}
    learners: dict = {}
    for row in data["rows"]:
        for sid, status in row.cells.items():
            if status == "unmarked":
                continue
            k = key_fn(row, sid)
            groups.setdefault(k, []).append(status)
            learners.setdefault(k, set()).add(row.learner.id)
    keys = order if order is not None else sorted(groups, key=lambda k: str(labels.get(k, k)).lower())
    out = []
    for k in keys:
        if k not in groups:
            continue
        t = tally(groups[k])
        out.append({"key": k, "label": labels.get(k, "Not set" if k is None else str(k)),
                    "learners": len(learners[k]), **t})
    return out
