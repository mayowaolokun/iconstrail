from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from app.activity import log_activity
from app.branding import MAX_UPLOAD_BYTES, LogoError, clean_logo
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.models import Organisation, User
from app.routers.learner_pages import flash, pop_flash, utc_now
from app.routers.pages import forbidden, redirect
from app.templating import COURSE_TERMS, duration, templates

router = APIRouter(prefix="/app/settings", include_in_schema=False)
# Logos are public (they appear on certificates), so this needs no sign-in
logo_router = APIRouter(include_in_schema=False)

email_check = TypeAdapter(EmailStr)
CHECK_IN_CHOICES = [15, 30, 45, 60, 90, 120, 180]
NAME_CHOICES = {"full": "Full name", "nickname": "Nickname"}


def settings_page(request, user, values=None, errors=None, status_code=200):
    org = user.organisation
    if values is None:
        values = {
            "name": org.name,
            "contact_email": org.contact_email or "",
            "course_term": org.course_term,
            "learner_name_default": org.learner_name_default,
            "check_in_minutes": org.check_in_minutes,
            "late_after_minutes": str(org.late_after_minutes),
            "attention_rate": str(org.attention_rate),
            "attention_missed": str(org.attention_missed),
            "family_access": org.family_access,
            "family_show_attendance": org.family_show_attendance,
            "family_show_progress": org.family_show_progress,
            "family_show_certificates": org.family_show_certificates,
        }
    return templates.TemplateResponse(request, "org_settings.html", {
        "user": user,
        "values": values,
        "errors": errors or [],
        "course_terms": COURSE_TERMS,
        "check_in_choices": CHECK_IN_CHOICES,
        "name_choices": NAME_CHOICES,
        "message": pop_flash(request),
    }, status_code=status_code)


def admin_only(request, user):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    return None


@router.get("")
def settings_form(request: Request, user: User | None = Depends(get_optional_user)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    return settings_page(request, user)


@router.post("")
def settings_save(
    request: Request,
    name: str = Form(""),
    contact_email: str = Form(""),
    course_term: str = Form("course"),
    learner_name_default: str = Form("full"),
    check_in_minutes: str = Form("60"),
    late_after_minutes: str = Form("10"),
    attention_rate: str = Form("75"),
    attention_missed: str = Form("3"),
    family_access: str = Form(""),
    family_show_attendance: str = Form(""),
    family_show_progress: str = Form(""),
    family_show_certificates: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    org = user.organisation

    values = {
        "name": name.strip(),
        "contact_email": contact_email.strip(),
        "course_term": course_term,
        "learner_name_default": learner_name_default,
        "check_in_minutes": int(check_in_minutes) if check_in_minutes.isdigit() else 60,
        "late_after_minutes": late_after_minutes.strip(),
        "attention_rate": attention_rate.strip(),
        "attention_missed": attention_missed.strip(),
        # A ticked checkbox sends a value; an unticked one sends nothing
        "family_access": bool(family_access),
        "family_show_attendance": bool(family_show_attendance),
        "family_show_progress": bool(family_show_progress),
        "family_show_certificates": bool(family_show_certificates),
    }
    errors: list[tuple[str, str]] = []

    if not 2 <= len(values["name"]) <= 200:
        errors.append(("name", "Organisation name: use between 2 and 200 characters."))
    if values["contact_email"]:
        try:
            values["contact_email"] = email_check.validate_python(values["contact_email"].lower())
        except ValidationError:
            errors.append(("contact_email", "Contact email: enter a valid email address, or leave it blank."))
    if values["course_term"] not in COURSE_TERMS:
        errors.append(("course_term", "Wording: choose one of the options."))
    if values["learner_name_default"] not in NAME_CHOICES:
        errors.append(("learner_name_default", "Name to show: choose one of the options."))
    if values["check_in_minutes"] not in CHECK_IN_CHOICES:
        errors.append(("check_in_minutes", "Check-in stays open: choose one of the options."))
    if not values["late_after_minutes"].isdigit() or not 0 <= int(values["late_after_minutes"]) <= 60:
        errors.append(("late_after_minutes", "Late after: enter a number of minutes from 0 to 60."))
    if not values["attention_rate"].isdigit() or not 0 <= int(values["attention_rate"]) <= 100:
        errors.append(("attention_rate", "Needs attention below: enter a percentage from 0 to 100."))
    if not values["attention_missed"].isdigit() or not 1 <= int(values["attention_missed"]) <= 10:
        errors.append(("attention_missed", "Absences in a row: enter a number from 1 to 10."))

    if errors:
        return settings_page(request, user, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    # Apply, and describe each change for the activity log
    changes = []

    def update(field, new, label, show=lambda v: v):
        old = getattr(org, field)
        if old != new:
            changes.append(f"{label} {show(old) if old not in (None, '') else 'not set'} → {show(new) if new not in (None, '') else 'not set'}")
            setattr(org, field, new)

    yes_no = lambda v: "on" if v else "off"
    update("name", values["name"], "Organisation name")
    update("contact_email", values["contact_email"] or None, "Contact email")
    update("course_term", values["course_term"], "Wording", lambda v: COURSE_TERMS[v][0])
    update("learner_name_default", values["learner_name_default"], "Default name shown", lambda v: NAME_CHOICES[v].lower())
    update("check_in_minutes", values["check_in_minutes"], "Check-in duration", duration)
    update("late_after_minutes", int(values["late_after_minutes"]), "Late after", duration)
    update("attention_rate", int(values["attention_rate"]), "Needs attention below", lambda v: f"{v}%")
    update("attention_missed", int(values["attention_missed"]), "Absences in a row before flagging")
    update("family_access", values["family_access"], "Family access", yes_no)
    update("family_show_attendance", values["family_show_attendance"], "Families see attendance", yes_no)
    update("family_show_progress", values["family_show_progress"], "Families see progress", yes_no)
    update("family_show_certificates", values["family_show_certificates"], "Families see certificates", yes_no)

    if changes:
        log_activity(db, user, "settings.changed", "Settings: " + "; ".join(changes))
        db.commit()
        flash(request, "Settings saved.")
    else:
        flash(request, "No changes to save.")
    return redirect("/app/settings")


# ---------- Logo ----------

@router.post("/logo")
def settings_logo_upload(
    request: Request,
    logo: UploadFile | None = File(None),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    # Read one byte more than allowed, so an oversized file is caught without reading all of it
    data = logo.file.read(MAX_UPLOAD_BYTES + 1) if logo is not None else b""
    try:
        png = clean_logo(data)
    except LogoError as exc:
        return settings_page(request, user, errors=[("logo", str(exc))], status_code=status.HTTP_400_BAD_REQUEST)

    org = user.organisation
    replacing = org.logo_updated_at is not None
    org.logo_png = png
    org.logo_updated_at = utc_now()
    log_activity(db, user, "settings.logo", "Replaced the organisation logo" if replacing else "Added an organisation logo")
    db.commit()
    flash(request, "Logo saved. It will appear on certificates from now on.")
    return redirect("/app/settings#logo-title")


@router.post("/logo/remove")
def settings_logo_remove(request: Request, csrf_token: str = Form(""),
                         user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    org = user.organisation
    if org.logo_updated_at is not None:
        org.logo_png = None
        org.logo_updated_at = None
        log_activity(db, user, "settings.logo", "Removed the organisation logo")
        db.commit()
        flash(request, "Logo removed.")
    return redirect("/app/settings#logo-title")


@logo_router.get("/org-logo/{org_id}.png")
def organisation_logo(org_id: int, db: Session = Depends(get_db)):
    org = db.scalar(select(Organisation).options(undefer(Organisation.logo_png)).where(Organisation.id == org_id))
    if org is None or not org.logo_png:
        return Response(status_code=404)
    # The page adds ?v=<time saved>, so a new logo shows straight away despite caching
    return Response(content=org.logo_png, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})
