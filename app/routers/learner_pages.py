from fastapi import APIRouter, Depends, Form, Request, status
from pydantic import ValidationError
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.models import Enrolment, Learner, Milestone, MilestoneProgress, Track, User
from app.routers.pages import redirect
from app.schemas import LearnerCreate
from app.templating import templates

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


# ---------- Helpers ----------

def flash(request: Request, message: str) -> None:
    """Store a one-off message to show on the next page."""
    request.session["flash"] = message


def pop_flash(request: Request) -> str | None:
    return request.session.pop("flash", None)


def active_tracks(db: Session, organisation_id: int) -> list[Track]:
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


def progress_summary(db: Session, learner_ids: list[int]) -> dict[int, dict]:
    """For each learner: their course names, milestones done, milestones in total, percent."""
    summary = {lid: {"tracks": [], "done": 0, "total": 0, "percent": 0} for lid in learner_ids}
    if not learner_ids:
        return summary

    enrolments = db.execute(
        select(Enrolment.learner_id, Track.id, Track.name)
        .join(Track, Enrolment.track_id == Track.id)
        .where(Enrolment.learner_id.in_(learner_ids))
        .order_by(Track.name)
    ).all()

    track_ids = {track_id for _, track_id, _ in enrolments}
    totals = {}
    if track_ids:
        totals = dict(db.execute(
            select(Milestone.track_id, func.count(Milestone.id))
            .where(Milestone.track_id.in_(track_ids))
            .group_by(Milestone.track_id)
        ).all())

    done = dict(db.execute(
        select(MilestoneProgress.learner_id, func.count(MilestoneProgress.id))
        .where(MilestoneProgress.learner_id.in_(learner_ids))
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
    track: str = "",
    sort: str = "name",
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")

    query = select(Learner).where(
        Learner.organisation_id == user.organisation_id,
        Learner.is_active.is_(True),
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

    track_id = int(track) if track.isdigit() else None
    if track_id:
        query = query.where(
            Learner.id.in_(select(Enrolment.learner_id).where(Enrolment.track_id == track_id))
        )

    if sort not in SORTS:
        sort = "name"
    learners = db.scalars(query.order_by(*SORTS[sort][1])).all()

    tracks = active_tracks(db, user.organisation_id)
    track_name = next((t.name for t in tracks if t.id == track_id), None)

    return templates.TemplateResponse(request, "learners.html", {
        "user": user,
        "learners": learners,
        "summary": progress_summary(db, [l.id for l in learners]),
        "tracks": tracks,
        "q": search,
        "track_id": track_id,
        "track_name": track_name,
        "sort": sort,
        "sorts": {key: label for key, (label, _) in SORTS.items()},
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
    errors: list[tuple[str, str]] = []

    if age_band and age_band not in AGE_BANDS:
        errors.append(("age_band", "Age band: choose one of the options."))
        age_band = ""  # don't pass an unknown code on to the schema as well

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

    if errors:
        return new_form(request, db, user, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    # Only enrol on courses that belong to this organisation
    allowed = {t.id for t in active_tracks(db, user.organisation_id)}
    chosen = [tid for tid in track_ids if tid in allowed]

    learner = Learner(
        organisation_id=user.organisation_id,
        **data.model_dump(exclude={"name_preference"}),
        name_preference=data.name_preference or user.organisation.learner_name_default,
    )
    learner.refresh_display_name()
    db.add(learner)
    db.flush()  # gives the learner an id before we enrol them
    for tid in chosen:
        db.add(Enrolment(learner_id=learner.id, track_id=tid))
    db.commit()

    flash(request, f"{learner.display_name} has been added.")
    return redirect("/app/learners")