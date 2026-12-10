from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Query, Request, status
from pydantic import ValidationError
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.certificates import can_issue
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.family_notify import milestone_digest, send_completion_email
from app.filters import chosen_courses, course_label, course_query
from app.models import (
    ActivityLog,
    Attendance,
    Certificate,
    Enrolment,
    FamilyLink,
    Learner,
    Milestone,
    MilestoneProgress,
    Track,
    User,
)
from app.routers.pages import forbidden, redirect
from app.schemas import LearnerCreate
from app.templating import ENROLMENT_STATUS, templates, words

router = APIRouter(prefix="/app/learners", include_in_schema=False)

# Stored code -> label people see. The codes match AgeBand in schemas.py
AGE_BANDS = {
    "under-5": "Under 5",
    "5-7": "5 to 7",
    "8-11": "8 to 11",
    "12-15": "12 to 15",
    "16-18": "16 to 18",
    "adult": "Adult",
}
templates.env.globals["age_band_label"] = lambda code: AGE_BANDS.get(code, code) if code else None

# Youngest band first; learners without a band go last
AGE_ORDER = case(
    {code: i for i, code in enumerate(AGE_BANDS)},
    value=Learner.age_band,
    else_=len(AGE_BANDS),
)

SORTS = {
    "name": ("Name (A to Z)", [Learner.display_name]),
    "newest": ("Newest first", [Learner.joined_at.desc()]),
    "oldest": ("Oldest first", [Learner.joined_at]),
    "age": ("Age band", [AGE_ORDER, Learner.display_name]),
}

LEARNER_LABELS = {
    "first_name": "First name",
    "last_name": "Last name",
    "nickname": "Nickname",
    "name_preference": "Name to show",
    "age_band": "Age band",
}

STATUS_ORDER = {"active": 0, "completed": 1, "transferred": 2, "withdrawn": 3}
MAX_NOTE = 500
ACTIVITY_LIMIT = 100  # latest entries loaded on a page; a full log page comes later


# ---------- Helpers ----------

def flash(request: Request, message: str) -> None:
    """Store a one-off success message to show on the next page."""
    request.session["flash"] = message


def pop_flash(request: Request) -> str | None:
    return request.session.pop("flash", None)


def flash_error(request: Request, message: str) -> None:
    request.session["flash_error"] = message


def pop_error(request: Request) -> str | None:
    return request.session.pop("flash_error", None)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def not_found(request: Request, user: User):
    return templates.TemplateResponse(request, "not_found.html", {"user": user}, status_code=404)


def admin_only(request: Request, user: User | None):
    """Returns a response to send instead, or None if the user is an admin."""
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    return None


def get_learner(db: Session, learner_id: int, organisation_id: int) -> Learner | None:
    """A learner from this organisation only."""
    return db.scalar(
        select(Learner).where(Learner.id == learner_id, Learner.organisation_id == organisation_id)
    )


def get_enrolment(db: Session, learner: Learner, enrolment_id: int) -> Enrolment | None:
    return db.scalar(
        select(Enrolment).where(Enrolment.id == enrolment_id, Enrolment.learner_id == learner.id)
    )


def active_tracks(db: Session, organisation_id: int) -> list[Track]:
    """Courses that can take new enrolments (archived courses are left out)."""
    return db.scalars(
        select(Track)
        .where(Track.organisation_id == organisation_id, Track.is_active.is_(True))
        .order_by(Track.name)
    ).all()


def learner_errors(exc: ValidationError) -> list[tuple[str, str]]:
    errors = []
    for err in exc.errors():
        # Rules that check several fields together have no single field, so point to First name
        field = str(err["loc"][0]) if err["loc"] else "first_name"
        message = err["msg"].removeprefix("Value error, ")
        label = LEARNER_LABELS.get(field, "This field")
        errors.append((field, message if not err["loc"] else f"{label}: {message}"))
    return errors


def validate_learner_form(first_name, last_name, nickname, name_preference, age_band):
    """Shared by Add and Edit. Returns (validated data or None, errors)."""
    errors: list[tuple[str, str]] = []
    if age_band and age_band not in AGE_BANDS:
        errors.append(("age_band", "Age band: choose one of the options."))
        age_band = ""
    data = None
    try:
        data = LearnerCreate(
            first_name=first_name,
            last_name=last_name,
            nickname=nickname,
            name_preference=name_preference if name_preference in ("full", "nickname") else None,
            age_band=age_band or None,
        )
    except ValidationError as exc:
        errors += learner_errors(exc)
    return (None if errors else data), errors


def progress_summary(db: Session, learner_ids: list[int]) -> dict[int, dict]:
    """For each learner: their active course names, active milestones done, total, percent."""
    summary = {lid: {"tracks": [], "done": 0, "total": 0, "percent": 0} for lid in learner_ids}
    if not learner_ids:
        return summary

    enrolments = db.execute(
        select(Enrolment.learner_id, Track.id, Track.name)
        .join(Track, Enrolment.track_id == Track.id)
        .where(Enrolment.learner_id.in_(learner_ids), Enrolment.status == "active")
        .order_by(Track.name)
    ).all()

    track_ids = {track_id for _, track_id, _ in enrolments}
    totals, done = {}, {}
    if track_ids:
        totals = dict(db.execute(
            select(Milestone.track_id, func.count(Milestone.id))
            .where(Milestone.track_id.in_(track_ids), Milestone.is_active.is_(True))
            .group_by(Milestone.track_id)
        ).all())
        done = dict(db.execute(
            select(MilestoneProgress.learner_id, func.count(MilestoneProgress.id))
            .join(Milestone, MilestoneProgress.milestone_id == Milestone.id)
            .where(
                MilestoneProgress.learner_id.in_(learner_ids),
                Milestone.track_id.in_(track_ids),
                Milestone.is_active.is_(True),
            )
            .group_by(MilestoneProgress.learner_id)
        ).all())

    for learner_id, track_id, track_name in enrolments:
        summary[learner_id]["tracks"].append(track_name)
        summary[learner_id]["total"] += totals.get(track_id, 0)

    for learner_id, s in summary.items():
        s["done"] = min(done.get(learner_id, 0), s["total"])
        s["percent"] = round(s["done"] / s["total"] * 100) if s["total"] else 0
    return summary


# ---------- Learner register ----------

@router.get("")
def learner_list(
    request: Request,
    q: str = "",
    track: list[str] = Query(default=[]),
    sort: str = "name",
    show: str = "active",
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")

    show = "archived" if show == "archived" else "active"
    query = select(Learner).where(
        Learner.organisation_id == user.organisation_id,
        Learner.is_active.is_(show == "active"),
    )
    search = q.strip()
    if search:
        pattern = f"%{search}%"
        query = query.where(or_(
            Learner.first_name.ilike(pattern),
            Learner.last_name.ilike(pattern),
            Learner.nickname.ilike(pattern),
            Learner.display_name.ilike(pattern),
        ))

    # Learners currently on any of the chosen courses
    tracks = active_tracks(db, user.organisation_id)
    chosen = chosen_courses(track, tracks)
    if chosen:
        query = query.where(
            Learner.id.in_(
                select(Enrolment.learner_id).where(
                    Enrolment.track_id.in_([c.id for c in chosen]),
                    Enrolment.status == "active",
                )
            )
        )

    if sort not in SORTS:
        sort = "name"
    learners = db.scalars(query.order_by(*SORTS[sort][1])).all()

    archived_count = db.scalar(
        select(func.count(Learner.id)).where(
            Learner.organisation_id == user.organisation_id,
            Learner.is_active.is_(False),
        )
    )


    return templates.TemplateResponse(request, "learners.html", {
        "user": user,
        "learners": learners,
        "summary": progress_summary(db, [l.id for l in learners]),
        "tracks": tracks,
        "q": search,
        "chosen": chosen,
        "course_qs": course_query(chosen),
        "course_label": course_label(chosen, words(user.organisation)["courses"]),
        "sort": sort,
        "sorts": {key: label for key, (label, _) in SORTS.items()},
        "show": show,
        "archived_count": archived_count,
        "message": pop_flash(request),
    })


# ---------- Add a learner (staff and admins) ----------

def new_form(request, db, user, values=None, errors=None, status_code=200):
    if values is None:
        values = {"track_ids": [], "name_preference": user.organisation.learner_name_default}
    return templates.TemplateResponse(request, "learner_new.html", {
        "user": user,
        "tracks": active_tracks(db, user.organisation_id),
        "age_bands": AGE_BANDS,
        "values": values,
        "errors": errors or [],
    }, status_code=status_code)


@router.get("/new")
def learner_new(request: Request, user: User | None = Depends(get_optional_user),
                db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    return new_form(request, db, user)


@router.post("/new")
def learner_create(
    request: Request,
    first_name: str = Form(""),
    last_name: str = Form(""),
    nickname: str = Form(""),
    name_preference: str = Form("full"),
    age_band: str = Form(""),
    track_ids: list[int] = Form(default=[]),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)

    values = {
        "first_name": first_name.strip(),
        "last_name": last_name.strip(),
        "nickname": nickname.strip(),
        "name_preference": name_preference,
        "age_band": age_band,
        "track_ids": track_ids,
    }
    data, errors = validate_learner_form(first_name, last_name, nickname, name_preference, age_band)
    if errors:
        return new_form(request, db, user, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    # Only enrol on active courses that belong to this organisation
    allowed = {t.id: t for t in active_tracks(db, user.organisation_id)}
    chosen = [allowed[tid] for tid in track_ids if tid in allowed]

    learner = Learner(
        organisation_id=user.organisation_id,
        **data.model_dump(exclude={"name_preference"}),
        name_preference=data.name_preference or user.organisation.learner_name_default,
    )
    learner.refresh_display_name()
    db.add(learner)
    db.flush()  # gives the learner an id before we enrol them and log it
    for course in chosen:
        db.add(Enrolment(learner_id=learner.id, track_id=course.id))

    summary = f"Added learner {learner.display_name}"
    if chosen:
        summary += " and enrolled on " + ", ".join(c.name for c in chosen)
    log_activity(db, user, "learner.created", summary, learner=learner)
    db.commit()

    flash(request, f"{learner.display_name} has been added.")
    return redirect(f"/app/learners/{learner.id}")


# ---------- Learner profile ----------

@router.get("/{learner_id}")
def learner_profile(
    request: Request,
    learner_id: int,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)

    done = {
        p.milestone_id: p
        for p in db.scalars(select(MilestoneProgress).where(MilestoneProgress.learner_id == learner.id))
    }

    enrolments = sorted(
        db.scalars(select(Enrolment).where(Enrolment.learner_id == learner.id)).all(),
        key=lambda e: (STATUS_ORDER.get(e.status, 9), e.track.name.lower()),
    )
    courses = []
    for e in enrolments:
        milestones = [m for m in e.track.milestones if m.is_active]
        done_count = sum(1 for m in milestones if m.id in done)
        total = len(milestones)
        courses.append({
            "enrolment": e,
            "course": e.track,
            "milestones": milestones,
            "done_count": done_count,
            "total": total,
            "percent": round(done_count / total * 100) if total else 0,
            "retired_achieved": [m for m in e.track.milestones if not m.is_active and m.id in done],
        })

    enrolled_ids = {e.track_id for e in enrolments}
    available = [t for t in active_tracks(db, user.organisation_id) if t.id not in enrolled_ids]

    sessions_attended = db.scalar(
        select(func.count(Attendance.id)).where(
            Attendance.learner_id == learner.id,
            Attendance.status.in_(["present", "late"]),
        )
    )

    activity = db.execute(
        select(ActivityLog, User)
        .outerjoin(User, ActivityLog.user_id == User.id)
        .where(ActivityLog.learner_id == learner.id)
        .order_by(ActivityLog.created_at.desc())
        .limit(ACTIVITY_LIMIT)
    ).all()
    activity_total = db.scalar(
        select(func.count(ActivityLog.id)).where(ActivityLog.learner_id == learner.id)
    )

    # Current family links, shown to all staff so they know who to contact
    family_links = db.scalars(
        select(FamilyLink)
        .where(FamilyLink.learner_id == learner.id, FamilyLink.is_active.is_(True))
        .order_by(FamilyLink.created_at)
    ).all()

    # Certificates by enrolment: the valid one (if any) and any revoked ones
    certificates: dict[int, dict] = {}
    for cert in db.scalars(
        select(Certificate).where(Certificate.learner_id == learner.id).order_by(Certificate.issued_at)
    ):
        entry = certificates.setdefault(cert.enrolment_id, {"valid": None, "revoked": []})
        if cert.is_valid:
            entry["valid"] = cert
        else:
            entry["revoked"].append(cert)
    can_issue_ids = {e.track_id for e in enrolments if can_issue(user, e.track)}

    return templates.TemplateResponse(request, "learner_profile.html", {
        "user": user,
        "learner": learner,
        "family_links": family_links,
        "certificates": certificates,
        "can_issue_ids": can_issue_ids,
        "courses": courses,
        "done": done,
        "available": available,
        "active_count": sum(1 for e in enrolments if e.status == "active"),
        "completed_count": sum(1 for e in enrolments if e.status == "completed"),
        "sessions_attended": sessions_attended,
        "activity": activity,
        "activity_total": activity_total,
        "message": pop_flash(request),
        "error": pop_error(request),
    })


# ---------- Edit learner details (admin only) ----------

def edit_form(request, user, learner, values, errors=None, status_code=200):
    return templates.TemplateResponse(request, "learner_edit.html", {
        "user": user,
        "learner": learner,
        "age_bands": AGE_BANDS,
        "values": values,
        "errors": errors or [],
    }, status_code=status_code)


@router.get("/{learner_id}/edit")
def learner_edit(request: Request, learner_id: int,
                 user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)
    return edit_form(request, user, learner, {
        "first_name": learner.first_name or "",
        "last_name": learner.last_name or "",
        "nickname": learner.nickname or "",
        "name_preference": learner.name_preference,
        "age_band": learner.age_band or "",
    })


@router.post("/{learner_id}/edit")
def learner_update(
    request: Request,
    learner_id: int,
    first_name: str = Form(""),
    last_name: str = Form(""),
    nickname: str = Form(""),
    name_preference: str = Form("full"),
    age_band: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)

    values = {
        "first_name": first_name.strip(),
        "last_name": last_name.strip(),
        "nickname": nickname.strip(),
        "name_preference": name_preference,
        "age_band": age_band,
    }
    data, errors = validate_learner_form(first_name, last_name, nickname, name_preference, age_band)
    if errors:
        return edit_form(request, user, learner, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    old_name = learner.display_name
    changes = []
    labels = {"first_name": "first name", "last_name": "last name", "nickname": "nickname"}
    for field, label in labels.items():
        new = getattr(data, field)
        if getattr(learner, field) != new:
            changes.append(f"{label} '{getattr(learner, field) or 'blank'}' → '{new or 'blank'}'")
            setattr(learner, field, new)
    if data.age_band != learner.age_band:
        changes.append(
            f"age band {AGE_BANDS.get(learner.age_band, 'Not set')} → {AGE_BANDS.get(data.age_band, 'Not set')}"
        )
        learner.age_band = data.age_band
    new_preference = data.name_preference or learner.name_preference
    if new_preference != learner.name_preference:
        changes.append(f"name shown → {'nickname' if new_preference == 'nickname' else 'full name'}")
        learner.name_preference = new_preference

    learner.refresh_display_name()
    if not changes:
        flash(request, "No changes to save.")
        return redirect(f"/app/learners/{learner.id}")

    log_activity(db, user, "learner.edited", f"Updated details for {old_name}: " + "; ".join(changes),
                 learner=learner)
    db.commit()
    flash(request, "Learner details saved.")
    return redirect(f"/app/learners/{learner.id}")


# ---------- Archive and restore a learner (admin only) ----------

@router.get("/{learner_id}/archive")
def learner_archive_confirm(request: Request, learner_id: int,
                            user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None or not learner.is_active:
        return not_found(request, user)
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Archive {learner.display_name}?",
        "points": [
            "They'll be removed from the learner register and check-in lists.",
            f"Their attendance, {words(user.organisation)['courses']} and milestones are kept and still count in reports.",
            "You can restore them at any time from the Archived tab.",
        ],
        "action": f"/app/learners/{learner.id}/archive",
        "button": "Archive learner",
        "cancel": f"/app/learners/{learner.id}",
    })


@router.post("/{learner_id}/archive")
def learner_archive(request: Request, learner_id: int, csrf_token: str = Form(""),
                    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None or not learner.is_active:
        return not_found(request, user)
    learner.is_active = False
    log_activity(db, user, "learner.archived", f"Archived {learner.display_name}", learner=learner)
    db.commit()
    flash(request, f"{learner.display_name} has been archived.")
    return redirect(f"/app/learners/{learner.id}")


@router.post("/{learner_id}/restore")
def learner_restore(request: Request, learner_id: int, csrf_token: str = Form(""),
                    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None or learner.is_active:
        return not_found(request, user)
    learner.is_active = True
    log_activity(db, user, "learner.restored", f"Restored {learner.display_name}", learner=learner)
    db.commit()
    flash(request, f"{learner.display_name} has been restored.")
    return redirect(f"/app/learners/{learner.id}")


# ---------- Enrol on a course (staff and admins) ----------

@router.post("/{learner_id}/enrol")
def learner_enrol(
    request: Request,
    learner_id: int,
    track_id: int = Form(0),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)
    back = f"/app/learners/{learner.id}"

    if not learner.is_active:
        W = words(user.organisation)
        flash_error(request, f"Restore this learner before enrolling them on a {W['course']}.")
        return redirect(back)

    course = next((t for t in active_tracks(db, user.organisation_id) if t.id == track_id), None)
    if course is None:
        flash_error(request, f"Choose a {words(user.organisation)['course']} to enrol on.")
        return redirect(back)

    existing = db.scalar(
        select(Enrolment).where(Enrolment.learner_id == learner.id, Enrolment.track_id == course.id)
    )
    if existing:
        if existing.status == "active":
            flash_error(request, f"{learner.display_name} is already enrolled on {course.name}.")
        else:
            flash_error(request, f"{learner.display_name} was on {course.name} before "
                                 f"({ENROLMENT_STATUS[existing.status].lower()}). An admin can re-enrol them below.")
        return redirect(back)

    db.add(Enrolment(learner_id=learner.id, track_id=course.id))
    log_activity(db, user, "enrolment.created", f"Enrolled {learner.display_name} on {course.name}",
                 learner=learner, track=course)
    db.commit()
    flash(request, f"Enrolled on {course.name}.")
    return redirect(back)


# ---------- Milestone checklist (staff and admins) ----------

@router.post("/{learner_id}/milestones/{milestone_id}/toggle")
def milestone_toggle(
    request: Request,
    learner_id: int,
    milestone_id: int,
    background_tasks: BackgroundTasks,
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)

    milestone = db.scalar(
        select(Milestone)
        .join(Track, Milestone.track_id == Track.id)
        .where(Milestone.id == milestone_id, Track.organisation_id == user.organisation_id)
    )
    if milestone is None:
        return not_found(request, user)
    back = f"/app/learners/{learner.id}#course-{milestone.track_id}"

    enrolment = db.scalar(
        select(Enrolment).where(Enrolment.learner_id == learner.id, Enrolment.track_id == milestone.track_id)
    )
    if not learner.is_active or enrolment is None or enrolment.status != "active" or not milestone.is_active:
        flash_error(request, f"Milestones can only be updated on a learner's active {words(user.organisation)['courses']}.")
        return redirect(back)

    progress = db.scalar(
        select(MilestoneProgress).where(
            MilestoneProgress.learner_id == learner.id,
            MilestoneProgress.milestone_id == milestone.id,
        )
    )
    new_progress = None
    if progress:
        log_activity(db, user, "milestone.removed",
                     f"Unticked '{milestone.title}' on {milestone.track.name}",
                     learner=learner, track=milestone.track)
        db.delete(progress)
        flash(request, f"'{milestone.title}' unticked.")
    else:
        new_progress = MilestoneProgress(learner_id=learner.id, milestone_id=milestone.id, recorded_by_id=user.id)
        db.add(new_progress)
        log_activity(db, user, "milestone.achieved",
                     f"Achieved '{milestone.title}' on {milestone.track.name}",
                     learner=learner, track=milestone.track)
        flash(request, f"'{milestone.title}' marked as achieved.")
    db.commit()
    if new_progress is not None:
        # Families get one gathered email a few minutes after the last tick (see app/family_notify.py)
        background_tasks.add_task(milestone_digest, learner.id, new_progress.id)
    return redirect(back)


# ---------- Complete a course (staff and admins) ----------

def completion_status(db: Session, learner: Learner, enrolment: Enrolment) -> tuple[int, int]:
    """(milestones achieved, active milestones in total) for this enrolment."""
    milestone_ids = [m.id for m in enrolment.track.milestones if m.is_active]
    if not milestone_ids:
        return 0, 0
    achieved = db.scalar(
        select(func.count(MilestoneProgress.id)).where(
            MilestoneProgress.learner_id == learner.id,
            MilestoneProgress.milestone_id.in_(milestone_ids),
        )
    )
    return achieved, len(milestone_ids)


def completion_block(request: Request, learner: Learner, enrolment: Enrolment, achieved: int, total: int,
                     W: dict):
    """Redirect with an explanation when the course can't be completed yet, otherwise None."""
    if total == 0:
        flash_error(request, f"{enrolment.track.name} has no milestones yet, so it can't be marked as completed. "
                             f"Ask an admin to add milestones to the {W['course']}.")
    elif achieved < total:
        flash_error(request, f"{learner.display_name} has achieved {achieved} of {total} milestones on "
                             f"{enrolment.track.name}. Every milestone must be achieved before the {W['course']} is completed.")
    else:
        return None
    return redirect(f"/app/learners/{learner.id}#course-{enrolment.track_id}")


@router.get("/{learner_id}/enrolments/{enrolment_id}/complete")
def enrolment_complete_confirm(request: Request, learner_id: int, enrolment_id: int,
                               user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None or enrolment.status != "active":
        return not_found(request, user)

    W = words(user.organisation)
    achieved, total = completion_status(db, learner, enrolment)
    if (blocked := completion_block(request, learner, enrolment, achieved, total, W)) is not None:
        return blocked

    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Mark {enrolment.track.name} as completed?",
        "points": [
            f"{learner.display_name} has achieved all {total} milestones on {enrolment.track.name}.",
            f"The {W['course']} moves to their completed {W['courses']}, with today's date.",
            f"They'll become eligible for a certificate for this {W['course']}.",
        ],
        "action": f"/app/learners/{learner.id}/enrolments/{enrolment.id}/complete",
        "button": "Mark as completed",
        "cancel": f"/app/learners/{learner.id}#course-{enrolment.track_id}",
    })


@router.post("/{learner_id}/enrolments/{enrolment_id}/complete")
def enrolment_complete(request: Request, learner_id: int, enrolment_id: int, background_tasks: BackgroundTasks,
                       csrf_token: str = Form(""),
                       user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None or enrolment.status != "active":
        return not_found(request, user)

    # Checked again here, in case a milestone was unticked or added since the page loaded
    achieved, total = completion_status(db, learner, enrolment)
    if (blocked := completion_block(request, learner, enrolment, achieved, total,
                                    words(user.organisation))) is not None:
        return blocked

    enrolment.status = "completed"
    enrolment.ended_at = utc_now()
    enrolment.ended_by_id = user.id
    log_activity(db, user, "enrolment.completed",
                 f"Completed {enrolment.track.name} ({total} of {total} milestones)",
                 learner=learner, track=enrolment.track)
    db.commit()
    background_tasks.add_task(send_completion_email, learner.id, enrolment.id)
    flash(request, f"{enrolment.track.name} marked as completed.")
    return redirect(f"/app/learners/{learner.id}")


# ---------- Withdraw or transfer (admin only) ----------

def end_form(request, user, learner, enrolment, mode, targets, values=None, errors=None, status_code=200):
    return templates.TemplateResponse(request, "enrolment_end.html", {
        "user": user, "learner": learner, "enrolment": enrolment, "mode": mode,
        "targets": targets, "values": values or {}, "errors": errors or [], "max_note": MAX_NOTE,
    }, status_code=status_code)


def transfer_targets(db: Session, user: User, learner: Learner) -> list[Track]:
    """Active courses the learner isn't currently active on."""
    active_ids = set(db.scalars(
        select(Enrolment.track_id).where(Enrolment.learner_id == learner.id, Enrolment.status == "active")
    ))
    return [t for t in active_tracks(db, user.organisation_id) if t.id not in active_ids]


@router.get("/{learner_id}/enrolments/{enrolment_id}/{mode}")
def enrolment_end_form(request: Request, learner_id: int, enrolment_id: int, mode: str,
                       user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if mode not in ("withdraw", "transfer"):
        return not_found(request, user)
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None or enrolment.status != "active":
        return not_found(request, user)
    return end_form(request, user, learner, enrolment, mode, transfer_targets(db, user, learner))


@router.post("/{learner_id}/enrolments/{enrolment_id}/{mode}")
def enrolment_end(
    request: Request,
    learner_id: int,
    enrolment_id: int,
    mode: str,
    note: str = Form(""),
    track_id: int = Form(0),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if mode not in ("withdraw", "transfer"):
        return not_found(request, user)
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None or enrolment.status != "active":
        return not_found(request, user)

    targets = transfer_targets(db, user, learner)
    note = note.strip()
    values = {"note": note, "track_id": track_id}
    errors: list[tuple[str, str]] = []
    if len(note) > MAX_NOTE:
        errors.append(("note", f"Reason: use {MAX_NOTE} characters or fewer."))
    target = next((t for t in targets if t.id == track_id), None)
    if mode == "transfer" and target is None:
        W = words(user.organisation)
        errors.append(("track_id", f"New {W['course']}: choose the {W['course']} they're moving to."))
    if errors:
        return end_form(request, user, learner, enrolment, mode, targets, values, errors,
                        status_code=status.HTTP_400_BAD_REQUEST)

    old_course = enrolment.track
    enrolment.status = "withdrawn" if mode == "withdraw" else "transferred"
    enrolment.ended_at = utc_now()
    enrolment.ended_by_id = user.id
    enrolment.end_note = ((f"Moved to {target.name}. " if mode == "transfer" else "") + note).strip() or None

    if mode == "transfer":
        existing = db.scalar(
            select(Enrolment).where(Enrolment.learner_id == learner.id, Enrolment.track_id == target.id)
        )
        if existing:
            # They were on this course before: bring that enrolment back, keeping earlier milestones
            existing.status = "active"
            existing.ended_at = existing.ended_by_id = existing.end_note = None
        else:
            db.add(Enrolment(learner_id=learner.id, track_id=target.id))
        summary = f"Transferred from {old_course.name} to {target.name}"
        flash(request, f"Moved from {old_course.name} to {target.name}.")
    else:
        summary = f"Withdrew from {old_course.name}"
        flash(request, f"Withdrawn from {old_course.name}.")
    if note:
        summary += f". Reason: {note}"
    log_activity(db, user, f"enrolment.{enrolment.status}", summary, learner=learner, track=old_course)
    db.commit()
    return redirect(f"/app/learners/{learner.id}")


# ---------- Re-enrol (admin only) ----------

@router.post("/{learner_id}/enrolments/{enrolment_id}/reactivate")
def enrolment_reactivate(request: Request, learner_id: int, enrolment_id: int, csrf_token: str = Form(""),
                         user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None or enrolment.status == "active":
        return not_found(request, user)
    if not learner.is_active or not enrolment.track.is_active:
        flash_error(request, f"Both the learner and the {words(user.organisation)['course']} need to be active to re-enrol.")
        return redirect(f"/app/learners/{learner.id}")

    previous = ENROLMENT_STATUS[enrolment.status].lower()
    enrolment.status = "active"
    enrolment.ended_at = enrolment.ended_by_id = enrolment.end_note = None
    log_activity(db, user, "enrolment.reactivated",
                 f"Re-enrolled on {enrolment.track.name} (was {previous})",
                 learner=learner, track=enrolment.track)
    db.commit()
    flash(request, f"Re-enrolled on {enrolment.track.name}. Earlier milestones are kept.")
    return redirect(f"/app/learners/{learner.id}#course-{enrolment.track_id}")