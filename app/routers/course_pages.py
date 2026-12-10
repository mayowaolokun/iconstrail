from fastapi import APIRouter, Depends, Form, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.models import (
    ActivityLog,
    Enrolment,
    Learner,
    LearningSession,
    Milestone,
    MilestoneProgress,
    Track,
    User,
)
from app.routers.learner_pages import ACTIVITY_LIMIT, flash, flash_error, pop_error, pop_flash
from app.routers.pages import forbidden, redirect
from app.templating import templates, words

router = APIRouter(prefix="/app/courses", include_in_schema=False)

MAX_MILESTONES = 50


# ---------- Helpers ----------

def get_course(db: Session, course_id: int, organisation_id: int) -> Track | None:
    """A course from this organisation only. Another organisation's course returns None."""
    return db.scalar(
        select(Track).where(Track.id == course_id, Track.organisation_id == organisation_id)
    )


def get_milestone(db: Session, course: Track, milestone_id: int) -> Milestone | None:
    return db.scalar(
        select(Milestone).where(Milestone.id == milestone_id, Milestone.track_id == course.id)
    )


def not_found(request: Request, user: User):
    return templates.TemplateResponse(request, "not_found.html", {"user": user}, status_code=404)


def admin_check(request: Request, user: User | None):
    """Returns a response to send instead, or None if the user is an admin."""
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    return None


def parse_milestones(text: str) -> list[str]:
    """One milestone per line. Blank lines are skipped and leading bullets are removed."""
    titles = []
    for line in text.splitlines():
        title = line.strip().lstrip("-•*").strip()
        if title:
            titles.append(title)
    return titles


def active_milestones(course: Track) -> list[Milestone]:
    return [m for m in course.milestones if m.is_active]


def retired_milestones(course: Track) -> list[Milestone]:
    return [m for m in course.milestones if not m.is_active]


def renumber(course: Track) -> None:
    """Keep active milestones numbered 1, 2, 3 ... with no gaps."""
    for position, milestone in enumerate(active_milestones(course), start=1):
        milestone.position = position


def milestone_title_error(titles: list[str], existing: list[str], W: dict) -> str | None:
    if any(len(t) < 2 or len(t) > 200 for t in titles):
        return "Milestones: each one needs between 2 and 200 characters."
    lowered = [t.lower() for t in titles]
    taken = {e.lower() for e in existing}
    if len(set(lowered)) != len(lowered) or any(t in taken for t in lowered):
        return f"Milestones: each one needs a different name from the others on this {W['course']}."
    return None


def course_name_error(db: Session, organisation_id: int, name: str, W: dict,
                      exclude_id: int | None = None) -> str | None:
    if len(name) < 2:
        return f"{W['Course']} name: use at least 2 characters."
    if len(name) > 100:
        return f"{W['Course']} name: use 100 characters or fewer."
    query = select(Track.id).where(
        Track.organisation_id == organisation_id,
        func.lower(Track.name) == name.lower(),
    )
    if exclude_id:
        query = query.where(Track.id != exclude_id)
    if db.scalar(query):
        return f"{W['Course']} name: you already have a {W['course']} with this name."
    return None


def active_staff(db: Session, user: User) -> list[User]:
    """Everyone in this organisation who can sign in, for choosing a course lead."""
    return db.scalars(
        select(User)
        .where(User.organisation_id == user.organisation_id, User.is_active.is_(True))
        .order_by(User.full_name)
    ).all()


def course_usage(db: Session, course: Track) -> dict:
    return {
        "enrolments": db.scalar(select(func.count(Enrolment.id)).where(Enrolment.track_id == course.id)),
        "sessions": db.scalar(select(func.count(LearningSession.id)).where(LearningSession.track_id == course.id)),
    }


def achieved_counts(db: Session, milestone_ids: list[int]) -> dict[int, int]:
    if not milestone_ids:
        return {}
    return dict(db.execute(
        select(MilestoneProgress.milestone_id, func.count(MilestoneProgress.id))
        .where(MilestoneProgress.milestone_id.in_(milestone_ids))
        .group_by(MilestoneProgress.milestone_id)
    ).all())


# ---------- Courses register ----------

@router.get("")
def course_list(
    request: Request,
    show: str = "active",
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")

    query = select(Track).where(Track.organisation_id == user.organisation_id)
    if show != "all":
        show = "active"
        query = query.where(Track.is_active.is_(True))
    courses = db.scalars(query.order_by(Track.name)).all()
    ids = [c.id for c in courses]

    milestone_counts, learner_counts = {}, {}
    if ids:
        milestone_counts = dict(db.execute(
            select(Milestone.track_id, func.count(Milestone.id))
            .where(Milestone.track_id.in_(ids), Milestone.is_active.is_(True))
            .group_by(Milestone.track_id)
        ).all())
        learner_counts = dict(db.execute(
            select(Enrolment.track_id, func.count(func.distinct(Enrolment.learner_id)))
            .join(Learner, Enrolment.learner_id == Learner.id)
            .where(
                Enrolment.track_id.in_(ids),
                Enrolment.status == "active",
                Learner.is_active.is_(True),
            )
            .group_by(Enrolment.track_id)
        ).all())

    return templates.TemplateResponse(request, "courses.html", {
        "user": user,
        "courses": courses,
        "milestone_counts": milestone_counts,
        "learner_counts": learner_counts,
        "show": show,
        "message": pop_flash(request),
    })


# ---------- Create a course (admin only) ----------

def new_form(request, user, values=None, errors=None, status_code=200):
    return templates.TemplateResponse(request, "course_new.html", {
        "user": user,
        "values": values or {},
        "errors": errors or [],
        "max_milestones": MAX_MILESTONES,
    }, status_code=status_code)


@router.get("/new")
def course_new(request: Request, user: User | None = Depends(get_optional_user)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    return new_form(request, user)


@router.post("/new")
def course_create(
    request: Request,
    name: str = Form(""),
    description: str = Form(""),
    milestones: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)

    W = words(user.organisation)
    values = {"name": name.strip(), "description": description.strip(), "milestones": milestones}
    titles = parse_milestones(milestones)
    errors: list[tuple[str, str]] = []

    if error := course_name_error(db, user.organisation_id, values["name"], W):
        errors.append(("name", error))
    if len(values["description"]) > 2000:
        errors.append(("description", "Description: use 2,000 characters or fewer."))
    if len(titles) > MAX_MILESTONES:
        errors.append(("milestones", f"Milestones: add up to {MAX_MILESTONES}. You can add more later."))
    elif error := milestone_title_error(titles, [], W):
        errors.append(("milestones", error))

    if errors:
        return new_form(request, user, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    course = Track(
        organisation_id=user.organisation_id,
        name=values["name"],
        description=values["description"] or None,
    )
    db.add(course)
    db.flush()  # gives the course an id before we add its milestones
    for position, title in enumerate(titles, start=1):
        db.add(Milestone(track_id=course.id, title=title, position=position))
    log_activity(db, user, "course.created",
                 f"Created {W['course']} '{course.name}' with {len(titles)} milestone{'' if len(titles) == 1 else 's'}",
                 track=course)
    db.commit()

    flash(request, f"{course.name} has been created.")
    return redirect(f"/app/courses/{course.id}")


# ---------- Course page ----------

@router.get("/{course_id}")
def course_detail(
    request: Request,
    course_id: int,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)

    milestones = active_milestones(course)
    milestone_ids = [m.id for m in milestones]

    enrolments = db.execute(
        select(Enrolment, Learner)
        .join(Learner, Enrolment.learner_id == Learner.id)
        .where(Enrolment.track_id == course.id, Learner.is_active.is_(True))
        .order_by(Learner.display_name)
    ).all()
    learner_ids = [learner.id for _, learner in enrolments]
    active_ids = {learner.id for enrolment, learner in enrolments if enrolment.status == "active"}

    done_by_learner, achieved_by_milestone = {}, {}
    if milestone_ids and learner_ids:
        rows = db.execute(
            select(MilestoneProgress.learner_id, MilestoneProgress.milestone_id)
            .where(
                MilestoneProgress.milestone_id.in_(milestone_ids),
                MilestoneProgress.learner_id.in_(learner_ids),
            )
        ).all()
        for learner_id, milestone_id in rows:
            done_by_learner[learner_id] = done_by_learner.get(learner_id, 0) + 1
            achieved_by_milestone[milestone_id] = achieved_by_milestone.get(milestone_id, 0) + 1

    activity = db.execute(
        select(ActivityLog, User)
        .outerjoin(User, ActivityLog.user_id == User.id)
        .where(ActivityLog.track_id == course.id)
        .order_by(ActivityLog.created_at.desc())
        .limit(ACTIVITY_LIMIT)
    ).all()
    activity_total = db.scalar(
        select(func.count(ActivityLog.id)).where(ActivityLog.track_id == course.id)
    )

    usage = course_usage(db, course)
    return templates.TemplateResponse(request, "course_detail.html", {
        "user": user,
        "course": course,
        "milestones": milestones,
        "enrolments": enrolments,
        "learner_count": len(learner_ids),
        "active_count": len(active_ids),
        "done_by_learner": done_by_learner,
        "achieved_by_milestone": achieved_by_milestone,
        "total": len(milestones),
        "activity": activity,
        "activity_total": activity_total,
        "can_delete": usage["enrolments"] == 0 and usage["sessions"] == 0,
        "message": pop_flash(request),
        "error": pop_error(request),
    })


# ---------- Edit course details (admin only) ----------

@router.get("/{course_id}/edit")
def course_edit(request: Request, course_id: int,
                user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)
    return templates.TemplateResponse(request, "course_edit.html", {
        "user": user, "course": course, "staff": active_staff(db, user),
        "values": {"name": course.name, "description": course.description or "",
                   "lead_user_id": course.lead_user_id or ""},
        "errors": [],
    })


@router.post("/{course_id}/edit")
def course_update(
    request: Request,
    course_id: int,
    name: str = Form(""),
    description: str = Form(""),
    lead_user_id: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)

    W = words(user.organisation)
    staff = active_staff(db, user)
    values = {"name": name.strip(), "description": description.strip(), "lead_user_id": lead_user_id}
    errors: list[tuple[str, str]] = []
    if error := course_name_error(db, user.organisation_id, values["name"], W, exclude_id=course.id):
        errors.append(("name", error))
    if len(values["description"]) > 2000:
        errors.append(("description", "Description: use 2,000 characters or fewer."))
    # Only active staff from this organisation can lead a course
    lead = next((p for p in staff if str(p.id) == lead_user_id), None)
    if lead_user_id and lead is None:
        errors.append(("lead_user_id", f"{W['Course']} lead: choose someone from the list."))
    if errors:
        return templates.TemplateResponse(request, "course_edit.html", {
            "user": user, "course": course, "staff": staff, "values": values, "errors": errors,
        }, status_code=status.HTTP_400_BAD_REQUEST)

    changes = []
    if values["name"] != course.name:
        changes.append(f"renamed from '{course.name}' to '{values['name']}'")
        course.name = values["name"]
    if (values["description"] or None) != course.description:
        changes.append("description updated")
        course.description = values["description"] or None
    new_lead_id = lead.id if lead else None
    if new_lead_id != course.lead_user_id:
        changes.append(f"lead set to {lead.full_name}" if lead else "lead removed")
        course.lead_user_id = new_lead_id

    if changes:
        log_activity(db, user, "course.edited", f"{W['Course']} {', '.join(changes)}", track=course)
        db.commit()
        flash(request, f"{W['Course']} details saved.")
    else:
        flash(request, "No changes to save.")
    return redirect(f"/app/courses/{course.id}")


# ---------- Manage milestones (admin only) ----------

def milestones_page(request, db, user, course, values=None, errors=None, status_code=200):
    all_ids = [m.id for m in course.milestones]
    return templates.TemplateResponse(request, "course_milestones.html", {
        "user": user,
        "course": course,
        "milestones": active_milestones(course),
        "retired": retired_milestones(course),
        "achieved": achieved_counts(db, all_ids),
        "values": values or {},
        "errors": errors or [],
        "max_milestones": MAX_MILESTONES,
        "message": pop_flash(request),
        "error": pop_error(request),
    }, status_code=status_code)


@router.get("/{course_id}/milestones")
def course_milestones(request: Request, course_id: int,
                      user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)
    return milestones_page(request, db, user, course)


@router.post("/{course_id}/milestones")
def milestones_add(
    request: Request,
    course_id: int,
    milestones: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)

    W = words(user.organisation)
    titles = parse_milestones(milestones)
    current = active_milestones(course)
    if not titles:
        error = "Milestones: type at least one milestone."
    elif len(current) + len(titles) > MAX_MILESTONES:
        error = f"Milestones: a {W['course']} can have up to {MAX_MILESTONES}. It has {len(current)} now."
    else:
        error = milestone_title_error(titles, [m.title for m in current], W)
    if error:
        return milestones_page(request, db, user, course, {"milestones": milestones},
                               [("milestones", error)], status_code=status.HTTP_400_BAD_REQUEST)

    start = len(current)
    for offset, title in enumerate(titles, start=1):
        db.add(Milestone(track_id=course.id, title=title, position=start + offset))
    log_activity(db, user, "milestone.added",
                 f"Added milestone{'' if len(titles) == 1 else 's'}: " + ", ".join(f"'{t}'" for t in titles),
                 track=course)
    db.commit()
    flash(request, f"Added {len(titles)} milestone{'' if len(titles) == 1 else 's'}.")
    return redirect(f"/app/courses/{course.id}/milestones")


@router.post("/{course_id}/milestones/{milestone_id}/rename")
def milestone_rename(
    request: Request,
    course_id: int,
    milestone_id: int,
    title: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    milestone = get_milestone(db, course, milestone_id) if course else None
    if milestone is None:
        return not_found(request, user)

    new_title = title.strip()
    if new_title == milestone.title:
        return redirect(f"/app/courses/{course.id}/milestones")
    others = [m.title for m in active_milestones(course) if m.id != milestone.id]
    if error := milestone_title_error([new_title], others, words(user.organisation)):
        flash_error(request, error)
        return redirect(f"/app/courses/{course.id}/milestones")

    log_activity(db, user, "milestone.renamed",
                 f"Renamed milestone '{milestone.title}' to '{new_title}'", track=course)
    milestone.title = new_title
    db.commit()
    flash(request, "Milestone renamed.")
    return redirect(f"/app/courses/{course.id}/milestones")


@router.post("/{course_id}/milestones/{milestone_id}/move")
def milestone_move(
    request: Request,
    course_id: int,
    milestone_id: int,
    direction: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    milestone = get_milestone(db, course, milestone_id) if course else None
    if milestone is None or not milestone.is_active:
        return not_found(request, user)

    ordered = active_milestones(course)
    index = ordered.index(milestone)
    target = index - 1 if direction == "up" else index + 1
    if 0 <= target < len(ordered):
        ordered[index], ordered[target] = ordered[target], ordered[index]
        for position, m in enumerate(ordered, start=1):
            m.position = position
        log_activity(db, user, "milestone.moved",
                     f"Moved milestone '{milestone.title}' {'up' if direction == 'up' else 'down'} to step {target + 1}",
                     track=course)
        db.commit()
    return redirect(f"/app/courses/{course.id}/milestones#m{milestone.id}")


@router.get("/{course_id}/milestones/{milestone_id}/remove")
def milestone_remove_confirm(request: Request, course_id: int, milestone_id: int,
                             user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    course = get_course(db, course_id, user.organisation_id)
    milestone = get_milestone(db, course, milestone_id) if course else None
    if milestone is None or not milestone.is_active:
        return not_found(request, user)

    achieved = achieved_counts(db, [milestone.id]).get(milestone.id, 0)
    if achieved:
        heading = f"Retire '{milestone.title}'?"
        points = [
            f"{achieved} learner{' has' if achieved == 1 else 's have'} already achieved this milestone, so it can't be deleted.",
            "Retiring it removes it from checklists and from progress percentages.",
            "Learners who achieved it keep it in their history, and you can restore it later.",
        ]
        button = "Retire milestone"
    else:
        heading = f"Delete '{milestone.title}'?"
        points = ["No learner has achieved this milestone yet, so it will be deleted completely."]
        button = "Delete milestone"

    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": heading,
        "points": points,
        "action": f"/app/courses/{course.id}/milestones/{milestone.id}/remove",
        "button": button,
        "cancel": f"/app/courses/{course.id}/milestones",
    })


@router.post("/{course_id}/milestones/{milestone_id}/remove")
def milestone_remove(
    request: Request,
    course_id: int,
    milestone_id: int,
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    milestone = get_milestone(db, course, milestone_id) if course else None
    if milestone is None or not milestone.is_active:
        return not_found(request, user)

    achieved = achieved_counts(db, [milestone.id]).get(milestone.id, 0)
    if achieved:
        milestone.is_active = False
        log_activity(db, user, "milestone.retired", f"Retired milestone '{milestone.title}'", track=course)
        message = f"'{milestone.title}' has been retired."
    else:
        log_activity(db, user, "milestone.deleted", f"Deleted milestone '{milestone.title}'", track=course)
        message = f"'{milestone.title}' has been deleted."
        db.delete(milestone)
        db.flush()
        db.refresh(course)
    renumber(course)
    db.commit()
    flash(request, message)
    return redirect(f"/app/courses/{course.id}/milestones")


@router.post("/{course_id}/milestones/{milestone_id}/restore")
def milestone_restore(
    request: Request,
    course_id: int,
    milestone_id: int,
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    milestone = get_milestone(db, course, milestone_id) if course else None
    if milestone is None or milestone.is_active:
        return not_found(request, user)

    current = active_milestones(course)
    if len(current) >= MAX_MILESTONES:
        flash_error(request, f"This {words(user.organisation)['course']} already has {MAX_MILESTONES} milestones. Remove one first.")
        return redirect(f"/app/courses/{course.id}/milestones")
    if milestone.title.lower() in {m.title.lower() for m in current}:
        flash_error(request, f"There's already an active milestone called '{milestone.title}'. Rename it first.")
        return redirect(f"/app/courses/{course.id}/milestones")

    milestone.is_active = True
    milestone.position = len(current) + 1
    log_activity(db, user, "milestone.restored", f"Restored milestone '{milestone.title}'", track=course)
    db.commit()
    flash(request, f"'{milestone.title}' has been restored as the last step.")
    return redirect(f"/app/courses/{course.id}/milestones")


# ---------- Archive, restore and delete a course (admin only) ----------

@router.get("/{course_id}/archive")
def course_archive_confirm(request: Request, course_id: int,
                           user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    course = get_course(db, course_id, user.organisation_id)
    if course is None or not course.is_active:
        return not_found(request, user)
    W = words(user.organisation)
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Archive '{course.name}'?",
        "points": [
            f"The {W['course']} will no longer appear when enrolling learners or creating sessions.",
            "All enrolments, milestones and progress are kept, and still count in reports.",
            f"You can restore the {W['course']} at any time.",
        ],
        "action": f"/app/courses/{course.id}/archive",
        "button": f"Archive {W['course']}",
        "cancel": f"/app/courses/{course.id}",
    })


@router.post("/{course_id}/archive")
def course_archive(request: Request, course_id: int, csrf_token: str = Form(""),
                   user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    if course is None or not course.is_active:
        return not_found(request, user)
    course.is_active = False
    log_activity(db, user, "course.archived", f"Archived {words(user.organisation)['course']} '{course.name}'", track=course)
    db.commit()
    flash(request, f"{course.name} has been archived.")
    return redirect(f"/app/courses/{course.id}")


@router.post("/{course_id}/restore")
def course_restore(request: Request, course_id: int, csrf_token: str = Form(""),
                   user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    if course is None or course.is_active:
        return not_found(request, user)
    course.is_active = True
    log_activity(db, user, "course.restored", f"Restored {words(user.organisation)['course']} '{course.name}'", track=course)
    db.commit()
    flash(request, f"{course.name} has been restored.")
    return redirect(f"/app/courses/{course.id}")


@router.get("/{course_id}/delete")
def course_delete_confirm(request: Request, course_id: int,
                          user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)
    W = words(user.organisation)
    usage = course_usage(db, course)
    if usage["enrolments"] or usage["sessions"]:
        flash_error(request, f"This {W['course']} has enrolments or sessions, so it can't be deleted. Archive it instead.")
        return redirect(f"/app/courses/{course.id}")
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Delete '{course.name}' permanently?",
        "points": [
            f"No learners or sessions use this {W['course']}, so it can be deleted.",
            f"The {W['course']} and its milestones will be removed. This can't be undone.",
            "The activity log keeps a record that it was deleted.",
        ],
        "action": f"/app/courses/{course.id}/delete",
        "button": f"Delete {W['course']}",
        "cancel": f"/app/courses/{course.id}",
        "danger": True,
    })


@router.post("/{course_id}/delete")
def course_delete(request: Request, course_id: int, csrf_token: str = Form(""),
                  user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_check(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    course = get_course(db, course_id, user.organisation_id)
    if course is None:
        return not_found(request, user)
    W = words(user.organisation)
    usage = course_usage(db, course)
    if usage["enrolments"] or usage["sessions"]:
        flash_error(request, f"This {W['course']} has enrolments or sessions, so it can't be deleted. Archive it instead.")
        return redirect(f"/app/courses/{course.id}")

    name = course.name
    for milestone in list(course.milestones):
        db.delete(milestone)
    db.delete(course)
    log_activity(db, user, "course.deleted", f"Deleted {W['course']} '{name}'")
    db.commit()
    flash(request, f"{name} has been deleted.")
    return redirect("/app/courses")