import secrets
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.attendance import ATTENDED, BUTTON_LABELS, STATUSES
from app.config import settings
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.family_notify import send_cancellation_email
from app.filters import chosen_courses, course_label, course_query
from app.models import Attendance, Enrolment, Learner, LearningSession, Track, User
from app.qr import qr_svg
from app.routers.learner_pages import active_tracks, flash, flash_error, not_found, pop_error, pop_flash
from app.routers.pages import redirect
from app.templating import UK, duration, templates, uk_time, words

router = APIRouter(prefix="/app/sessions", include_in_schema=False)

MAX_REPEAT = 20
MAX_NOTE = 500
SHARED_DEVICE_LIMIT = 3  # one phone checking in this many learners gets flagged for staff
MARKS = BUTTON_LABELS  # present, late, authorised, absent (full names in app/attendance.py)
METHOD_LABELS = {"qr": "Self check-in", "staff": "Marked by staff", "facilitator": "Marked by staff"}
STATE_LABELS = {
    "cancelled": "Cancelled",
    "open": "Check-in open",
    "today": "Today",
    "upcoming": "Upcoming",
    "held": "Held",
}


# ---------- Helpers ----------

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_utc(day: date, at: time) -> datetime:
    """A UK date and clock time, stored as UTC. Handles GMT and BST automatically."""
    return datetime.combine(day, at, tzinfo=UK).astimezone(timezone.utc)


def start_of_today_utc() -> datetime:
    return to_utc(utc_now().astimezone(UK).date(), time.min)


def get_session(db: Session, session_id: int, organisation_id: int) -> LearningSession | None:
    return db.scalar(
        select(LearningSession).where(
            LearningSession.id == session_id,
            LearningSession.organisation_id == organisation_id,
        )
    )


def check_in_open(s: LearningSession) -> bool:
    return bool(s.check_in_token and s.check_in_expires_at and s.check_in_expires_at > utc_now())


def check_in_url(s: LearningSession) -> str:
    return f"{settings.base_url.rstrip('/')}/check-in/{s.check_in_token}"


def session_state(s: LearningSession) -> str:
    if s.is_cancelled:
        return "cancelled"
    if check_in_open(s):
        return "open"
    if s.starts_at.astimezone(UK).date() == utc_now().astimezone(UK).date():
        return "today"
    return "upcoming" if s.starts_at > utc_now() else "held"


templates.env.globals["session_state"] = session_state
templates.env.globals["session_state_label"] = lambda key: STATE_LABELS.get(key, key)
templates.env.globals["attendance_method"] = lambda m: METHOD_LABELS.get(m, m)


def expected_learners(db: Session, s: LearningSession) -> list[Learner]:
    """Active learners actively enrolled on the session's course (or everyone, if no course)."""
    query = select(Learner).where(
        Learner.organisation_id == s.organisation_id,
        Learner.is_active.is_(True),
    )
    if s.track_id is not None:
        query = query.where(
            Learner.id.in_(
                select(Enrolment.learner_id).where(
                    Enrolment.track_id == s.track_id,
                    Enrolment.status == "active",
                )
            )
        )
    return list(db.scalars(query.order_by(Learner.display_name)).all())


def register_rows(db: Session, s: LearningSession) -> list[dict]:
    """Everyone expected, plus anyone already marked who has since left the course."""
    marks = {a.learner_id: a for a in db.scalars(select(Attendance).where(Attendance.session_id == s.id))}
    learners = expected_learners(db, s)
    expected_ids = {l.id for l in learners}
    extra_ids = [lid for lid in marks if lid not in expected_ids]
    if extra_ids:
        learners += list(db.scalars(select(Learner).where(Learner.id.in_(extra_ids))))
        learners.sort(key=lambda l: l.display_name.lower())

    # How many learners each phone checked in, so shared phones can be flagged
    per_phone: dict[str, int] = {}
    for a in marks.values():
        if a.method == "qr" and a.device_hash:
            per_phone[a.device_hash] = per_phone.get(a.device_hash, 0) + 1

    rows = []
    for l in learners:
        m = marks.get(l.id)
        shared = per_phone.get(m.device_hash, 0) if m and m.method == "qr" and m.device_hash else 0
        rows.append({
            "learner": l,
            "mark": m,
            "expected": l.id in expected_ids,
            "shared_device": shared if shared >= SHARED_DEVICE_LIMIT else 0,
        })
    return rows


def count_marks(rows: list[dict]) -> dict:
    counts = {"present": 0, "late": 0, "authorised": 0, "absent": 0, "unmarked": 0}
    for row in rows:
        counts[row["mark"].status if row["mark"] else "unmarked"] += 1
    counts["attended"] = counts["present"] + counts["late"]
    counts["total"] = len(rows)
    return counts


def mark_meta(mark: Attendance | None) -> str:
    if mark is None:
        return "Not marked"
    when = mark.updated_at or mark.checked_in_at
    return f"{METHOD_LABELS.get(mark.method, mark.method)} · {uk_time(when)}"


templates.env.globals["mark_meta"] = mark_meta


def session_label(s: LearningSession) -> str:
    return f"{s.title} ({s.starts_at.astimezone(UK).strftime('%d %b %Y')})"


def course_choices(db: Session, user: User, current: Track | None = None) -> list[Track]:
    tracks = active_tracks(db, user.organisation_id)
    if current is not None and current not in tracks:
        tracks = [current] + tracks  # keep an archived course selectable when editing
    return tracks


def parse_session_form(db, user, title, track_id, day, start_time, end_time, location,
                       repeat_weeks="1", current_track=None, allow_repeat=True):
    values = {
        "title": title.strip(), "track_id": track_id, "day": day, "start_time": start_time,
        "end_time": end_time, "location": location.strip(), "repeat_weeks": repeat_weeks,
    }
    errors: list[tuple[str, str]] = []
    parsed = {}

    if not 2 <= len(values["title"]) <= 200:
        errors.append(("title", "Session title: use between 2 and 200 characters."))

    parsed["course"] = None
    if track_id:
        choices = course_choices(db, user, current_track)
        parsed["course"] = next((t for t in choices if str(t.id) == track_id), None)
        if parsed["course"] is None:
            W = words(user.organisation)
            errors.append(("track_id", f"{W['Course']}: choose a {W['course']} from the list."))

    try:
        parsed["day"] = date.fromisoformat(day)
    except ValueError:
        errors.append(("day", "Date: enter the date of the session."))
    try:
        parsed["start"] = time.fromisoformat(start_time)
    except ValueError:
        errors.append(("start_time", "Start time: enter the start time."))
    parsed["end"] = None
    if end_time:
        try:
            parsed["end"] = time.fromisoformat(end_time)
        except ValueError:
            errors.append(("end_time", "End time: enter a valid time, or leave it blank."))
    if parsed.get("start") and parsed.get("end") and parsed["end"] <= parsed["start"]:
        errors.append(("end_time", "End time: must be after the start time."))

    if len(values["location"]) > 200:
        errors.append(("location", "Location: use 200 characters or fewer."))

    parsed["repeat"] = 1
    if allow_repeat:
        if not repeat_weeks.isdigit() or not 1 <= int(repeat_weeks) <= MAX_REPEAT:
            errors.append(("repeat_weeks", f"Repeat: choose between 1 and {MAX_REPEAT} weeks."))
        else:
            parsed["repeat"] = int(repeat_weeks)

    return values, errors, parsed


# ---------- Sessions register ----------

@router.get("")
def session_list(
    request: Request,
    view: str = "upcoming",
    track: list[str] = Query(default=[]),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")

    view = view if view in ("upcoming", "past", "cancelled") else "upcoming"
    query = select(LearningSession).where(LearningSession.organisation_id == user.organisation_id)
    today = start_of_today_utc()
    if view == "cancelled":
        query = query.where(LearningSession.is_cancelled.is_(True)).order_by(LearningSession.starts_at.desc())
    elif view == "past":
        query = query.where(LearningSession.is_cancelled.is_(False), LearningSession.starts_at < today) \
                     .order_by(LearningSession.starts_at.desc())
    else:
        query = query.where(LearningSession.is_cancelled.is_(False), LearningSession.starts_at >= today) \
                     .order_by(LearningSession.starts_at)

    # Sessions for any of the chosen courses
    tracks = active_tracks(db, user.organisation_id)
    chosen = chosen_courses(track, tracks)
    if chosen:
        query = query.where(LearningSession.track_id.in_([c.id for c in chosen]))
    sessions = db.scalars(query.limit(500)).all()

    ids = [s.id for s in sessions]
    attended = {}
    if ids:
        attended = dict(db.execute(
            select(Attendance.session_id, func.count(Attendance.id))
            .where(Attendance.session_id.in_(ids), Attendance.status.in_(ATTENDED))
            .group_by(Attendance.session_id)
        ).all())

    return templates.TemplateResponse(request, "sessions.html", {
        "user": user,
        "sessions": sessions,
        "attended": attended,
        "view": view,
        "tracks": tracks,
        "chosen": chosen,
        "course_qs": course_query(chosen),
        "course_label": course_label(chosen, words(user.organisation)["courses"]),
        "message": pop_flash(request),
    })


# ---------- Schedule sessions ----------

def form_page(request, db, user, mode, values, errors=None, session=None, status_code=200):
    return templates.TemplateResponse(request, "session_form.html", {
        "user": user,
        "mode": mode,
        "session": session,
        "tracks": course_choices(db, user, session.track if session else None),
        "values": values,
        "errors": errors or [],
        "max_repeat": MAX_REPEAT,
    }, status_code=status_code)


@router.get("/new")
def session_new(request: Request, track: str = "",
                user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    today = utc_now().astimezone(UK).date().isoformat()
    return form_page(request, db, user, "new", {
        "title": "", "track_id": track, "day": today, "start_time": "10:00",
        "end_time": "12:00", "location": "", "repeat_weeks": "1",
    })


@router.post("/new")
def session_create(
    request: Request,
    title: str = Form(""),
    track_id: str = Form(""),
    day: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    location: str = Form(""),
    repeat_weeks: str = Form("1"),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)

    values, errors, p = parse_session_form(db, user, title, track_id, day, start_time, end_time,
                                           location, repeat_weeks)
    if errors:
        return form_page(request, db, user, "new", values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    created = []
    for week in range(p["repeat"]):
        session_day = p["day"] + timedelta(weeks=week)  # same UK clock time every week, even across BST
        s = LearningSession(
            organisation_id=user.organisation_id,
            track_id=p["course"].id if p["course"] else None,
            title=values["title"],
            starts_at=to_utc(session_day, p["start"]),
            ends_at=to_utc(session_day, p["end"]) if p["end"] else None,
            location=values["location"] or None,
            created_by_id=user.id,
        )
        db.add(s)
        created.append(s)

    first = p["day"].strftime("%d %b %Y")
    summary = (f"Scheduled '{values['title']}' on {first}" if p["repeat"] == 1
               else f"Scheduled {p['repeat']} weekly sessions of '{values['title']}' from {first}")
    log_activity(db, user, "session.created", summary, track=p["course"])
    db.commit()

    if p["repeat"] == 1:
        flash(request, "Session scheduled.")
        return redirect(f"/app/sessions/{created[0].id}")
    flash(request, f"{p['repeat']} weekly sessions scheduled.")
    return redirect("/app/sessions")


# ---------- Session page and register ----------

@router.get("/{session_id}")
def session_detail(request: Request, session_id: int,
                   user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)

    rows = register_rows(db, s)
    is_open = check_in_open(s)
    return templates.TemplateResponse(request, "session_detail.html", {
        "user": user,
        "s": s,
        "rows": rows,
        "counts": count_marks(rows),
        "marks": MARKS,
        "is_open": is_open,
        "qr": qr_svg(check_in_url(s)) if is_open else None,
        "check_in_url": check_in_url(s) if is_open else None,
        "message": pop_flash(request),
        "error": pop_error(request),
    })


@router.get("/{session_id}/sign-in-sheet.pdf")
def session_sign_in_sheet(session_id: int, request: Request,
                          user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    """A printable sheet with every expected learner's name, for offline registers and fire safety."""
    from fastapi.responses import Response
    from app.attendance_pdf import build_signin_pdf
    from app.routers.learner_pages import AGE_BANDS
    if user is None:
        return redirect("/login")
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)
    pdf = build_signin_pdf(org=user.organisation, session=s, learners=expected_learners(db, s),
                           course_name=s.track.name if s.track else None, age_labels=AGE_BANDS)
    day = s.starts_at.astimezone(UK).date().isoformat()
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="sign-in-sheet-{day}-{s.id}.pdf"'})


@router.post("/{session_id}/mark")
def session_mark(
    request: Request,
    session_id: int,
    learner_id: int = Form(0),
    mark: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    is_fetch = request.headers.get("x-requested-with") == "fetch"

    def fail(message: str, code: int = 400):
        if is_fetch:
            return JSONResponse({"ok": False, "message": message}, status_code=code)
        flash_error(request, message)
        return redirect(f"/app/sessions/{session_id}")

    if user is None:
        return fail("Your session has ended. Please sign in again.", 401) if is_fetch else redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return fail("Session not found.", 404)
    if s.is_cancelled:
        return fail("This session is cancelled. Restore it to take the register.")
    if mark not in MARKS and mark != "clear":
        return fail("Choose Present, Late, Authorised absence or Absent.")

    row = next((r for r in register_rows(db, s) if r["learner"].id == learner_id), None)
    if row is None:
        return fail("That learner isn't on this session's register.")
    learner, existing = row["learner"], row["mark"]

    if mark == "clear":
        if existing:
            db.delete(existing)
            log_activity(db, user, "attendance.cleared",
                         f"Cleared attendance for {session_label(s)}", learner=learner, track=s.track)
    elif existing is None:
        db.add(Attendance(session_id=s.id, learner_id=learner.id, status=mark,
                          method="staff", marked_by_id=user.id))
        log_activity(db, user, "attendance.marked",
                     f"Marked {STATUSES[mark].lower()} for {session_label(s)}", learner=learner, track=s.track)
    elif existing.status != mark or existing.method != "staff":
        old = STATUSES.get(existing.status, existing.status).lower()
        existing.status, existing.method = mark, "staff"
        existing.marked_by_id, existing.updated_at = user.id, utc_now()
        log_activity(db, user, "attendance.changed",
                     f"Changed attendance from {old} to {STATUSES[mark].lower()} for {session_label(s)}",
                     learner=learner, track=s.track)
    db.commit()

    if not is_fetch:
        return redirect(f"/app/sessions/{s.id}#learner-{learner.id}")

    rows = register_rows(db, s)
    new_mark = next(r["mark"] for r in rows if r["learner"].id == learner.id)
    return JSONResponse({
        "ok": True,
        "status": new_mark.status if new_mark else "",
        "meta": mark_meta(new_mark),
        "counts": count_marks(rows),
        "message": f"{learner.display_name}: {STATUSES.get(mark, 'not marked')}",
    })


@router.post("/{session_id}/mark-all")
def session_mark_all(request: Request, session_id: int, csrf_token: str = Form(""),
                     user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)
    if s.is_cancelled:
        flash_error(request, "This session is cancelled. Restore it to take the register.")
        return redirect(f"/app/sessions/{s.id}")

    marked = 0
    for row in register_rows(db, s):
        if row["mark"] is None and row["expected"]:
            db.add(Attendance(session_id=s.id, learner_id=row["learner"].id, status="present",
                              method="staff", marked_by_id=user.id))
            log_activity(db, user, "attendance.marked", f"Marked present for {session_label(s)}",
                         learner=row["learner"], track=s.track)
            marked += 1
    db.commit()
    flash(request, f"Marked {marked} learner{'' if marked == 1 else 's'} as present." if marked
          else "Everyone already has a mark.")
    return redirect(f"/app/sessions/{s.id}#register")


# ---------- QR check-in ----------

@router.post("/{session_id}/check-in/open")
def check_in_start(request: Request, session_id: int, csrf_token: str = Form(""),
                   user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)
    if s.is_cancelled:
        flash_error(request, "This session is cancelled, so check-in can't be opened.")
        return redirect(f"/app/sessions/{s.id}")

    minutes = s.organisation.check_in_minutes  # set by admins on the Settings page
    s.check_in_token = secrets.token_urlsafe(24)
    s.check_in_expires_at = utc_now() + timedelta(minutes=minutes)
    log_activity(db, user, "checkin.opened", f"Opened QR check-in for {session_label(s)}", track=s.track)
    db.commit()
    flash(request, f"Check-in is open for {duration(minutes)}.")
    return redirect(f"/app/sessions/{s.id}")


@router.post("/{session_id}/check-in/close")
def check_in_stop(request: Request, session_id: int, csrf_token: str = Form(""),
                  user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)
    s.check_in_token = None
    s.check_in_expires_at = None
    log_activity(db, user, "checkin.closed", f"Closed QR check-in for {session_label(s)}", track=s.track)
    db.commit()
    flash(request, "Check-in closed. The QR code no longer works.")
    return redirect(f"/app/sessions/{s.id}")


@router.get("/{session_id}/qr")
def check_in_display(request: Request, session_id: int,
                     user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)
    if not check_in_open(s):
        flash_error(request, "Check-in isn't open. Open it first to show the QR code.")
        return redirect(f"/app/sessions/{s.id}")
    return templates.TemplateResponse(request, "session_qr.html", {
        "user": user, "s": s, "qr": qr_svg(check_in_url(s)), "check_in_url": check_in_url(s),
    })


# ---------- Edit, cancel and restore ----------

@router.get("/{session_id}/edit")
def session_edit(request: Request, session_id: int,
                 user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)
    return form_page(request, db, user, "edit", {
        "title": s.title,
        "track_id": str(s.track_id or ""),
        "day": s.starts_at.astimezone(UK).date().isoformat(),
        "start_time": s.starts_at.astimezone(UK).strftime("%H:%M"),
        "end_time": s.ends_at.astimezone(UK).strftime("%H:%M") if s.ends_at else "",
        "location": s.location or "",
    }, session=s)


@router.post("/{session_id}/edit")
def session_update(
    request: Request,
    session_id: int,
    title: str = Form(""),
    track_id: str = Form(""),
    day: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    location: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None:
        return not_found(request, user)

    values, errors, p = parse_session_form(db, user, title, track_id, day, start_time, end_time, location,
                                           current_track=s.track, allow_repeat=False)
    if errors:
        return form_page(request, db, user, "edit", values, errors, session=s,
                         status_code=status.HTTP_400_BAD_REQUEST)

    s.title = values["title"]
    s.track_id = p["course"].id if p["course"] else None
    s.starts_at = to_utc(p["day"], p["start"])
    s.ends_at = to_utc(p["day"], p["end"]) if p["end"] else None
    s.location = values["location"] or None
    log_activity(db, user, "session.edited", f"Updated session {session_label(s)}", track=p["course"])
    db.commit()
    flash(request, "Session updated.")
    return redirect(f"/app/sessions/{s.id}")


@router.get("/{session_id}/cancel")
def session_cancel_form(request: Request, session_id: int,
                        user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    s = get_session(db, session_id, user.organisation_id)
    if s is None or s.is_cancelled:
        return not_found(request, user)
    return templates.TemplateResponse(request, "session_cancel.html", {
        "user": user, "s": s, "values": {}, "errors": [], "max_note": MAX_NOTE,
    })


@router.post("/{session_id}/cancel")
def session_cancel(request: Request, session_id: int, background_tasks: BackgroundTasks,
                   note: str = Form(""), csrf_token: str = Form(""),
                   user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None or s.is_cancelled:
        return not_found(request, user)
    note = note.strip()
    if len(note) > MAX_NOTE:
        return templates.TemplateResponse(request, "session_cancel.html", {
            "user": user, "s": s, "values": {"note": note},
            "errors": [("note", f"Reason: use {MAX_NOTE} characters or fewer.")], "max_note": MAX_NOTE,
        }, status_code=status.HTTP_400_BAD_REQUEST)

    s.is_cancelled = True
    s.cancel_note = note or None
    s.check_in_token = s.check_in_expires_at = None
    log_activity(db, user, "session.cancelled",
                 f"Cancelled {session_label(s)}" + (f". Reason: {note}" if note else ""), track=s.track)
    db.commit()
    # Families of expected learners are told straight away (future sessions only)
    background_tasks.add_task(send_cancellation_email, s.id)
    flash(request, "Session cancelled. It's kept in the Cancelled tab and can be restored.")
    return redirect(f"/app/sessions/{s.id}")


@router.post("/{session_id}/restore")
def session_restore(request: Request, session_id: int, csrf_token: str = Form(""),
                    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    s = get_session(db, session_id, user.organisation_id)
    if s is None or not s.is_cancelled:
        return not_found(request, user)
    s.is_cancelled = False
    s.cancel_note = None
    log_activity(db, user, "session.restored", f"Restored {session_label(s)}", track=s.track)
    db.commit()
    flash(request, "Session restored.")
    return redirect(f"/app/sessions/{s.id}")