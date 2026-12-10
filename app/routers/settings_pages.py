from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, status
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.mailer import send_email
from app.models import Invitation, User
from app.routers.learner_pages import flash, flash_error, pop_error, pop_flash
from app.routers.pages import ROLE_NAMES, forbidden, password_errors, redirect, start_session
from app.security import hash_password, verify_password
from app.templating import templates

router = APIRouter(include_in_schema=False)
email_check = TypeAdapter(EmailStr)

ROLE_DESCRIPTIONS = {
    "admin": "Admins can do everything: edit or archive learners, manage courses and milestones, and manage the team.",
    "facilitator": "Staff can add learners, enrol them on courses, take attendance and tick milestones.",
}


# =====================================================================
# Your account (everyone)
# =====================================================================

def account_page(request, user, values=None, errors=None, status_code=200):
    return templates.TemplateResponse(request, "account.html", {
        "user": user,
        "values": values or {},
        "errors": errors or [],
        "message": pop_flash(request),
        "error": pop_error(request),
    }, status_code=status_code)


@router.get("/app/account")
def account(request: Request, user: User | None = Depends(get_optional_user)):
    if user is None:
        return redirect("/login")
    return account_page(request, user)


@router.post("/app/account/name")
def account_name(
    request: Request,
    full_name: str = Form(""),
    job_title: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)

    new_name = full_name.strip()
    new_title = job_title.strip()
    values = {"full_name": new_name, "job_title": new_title}
    errors = []
    if not 2 <= len(new_name) <= 200:
        errors.append(("full_name", "Your name: use between 2 and 200 characters."))
    if len(new_title) > 100:
        errors.append(("job_title", "Job title: use 100 characters or fewer."))
    if errors:
        return account_page(request, user, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    changes = []
    if new_name != user.full_name:
        changes.append(f"changed their name to {new_name}")
        user.full_name = new_name
    if (new_title or None) != user.job_title:
        changes.append(f"set their job title to '{new_title}'" if new_title else "removed their job title")
        user.job_title = new_title or None
    if changes:
        log_activity(db, user, "account.details_changed", f"{user.full_name} " + " and ".join(changes))
        db.commit()
        flash(request, "Your details have been updated.")
    return redirect("/app/account")


@router.post("/app/account/email")
def account_email(
    request: Request,
    background_tasks: BackgroundTasks,
    new_email: str = Form(""),
    email_password: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)

    values = {"new_email": new_email.strip()}
    errors: list[tuple[str, str]] = []
    candidate = values["new_email"].lower()
    try:
        email_check.validate_python(candidate)
    except ValidationError:
        errors.append(("new_email", "New email address: enter a valid email address."))
    if not errors and candidate == user.email:
        errors.append(("new_email", "New email address: this is already your email address."))
    if not errors and db.scalar(select(User.id).where(User.email == candidate)):
        errors.append(("new_email", "New email address: this email is already used by another account."))
    if not verify_password(email_password, user.hashed_password):
        errors.append(("email_password", "Current password: the password is incorrect."))
    if errors:
        return account_page(request, user, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    old_email = user.email
    user.email = candidate
    log_activity(db, user, "account.email_changed", f"{user.full_name} changed their sign-in email")
    db.commit()

    # Tell the old address, so a takeover is noticed quickly
    background_tasks.add_task(
        send_email, old_email, "Your IconsTrail email address was changed",
        f"Hello {user.full_name},\n\nThe email address for your IconsTrail account was changed to {candidate}.\n\n"
        f"If you didn't do this, contact your organisation's admin straight away.\n\nIconsTrail",
    )
    flash(request, f"Your email is now {candidate}. Use it next time you sign in.")
    return redirect("/app/account")


@router.post("/app/account/password")
def account_password(
    request: Request,
    background_tasks: BackgroundTasks,
    current_password: str = Form(""),
    password: str = Form(""),
    confirm_password: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)

    errors: list[tuple[str, str]] = []
    if not verify_password(current_password, user.hashed_password):
        errors.append(("current_password", "Current password: the password is incorrect."))
    errors += password_errors(password, confirm_password)
    if not errors and verify_password(password, user.hashed_password):
        errors.append(("password", "New password: choose a different password from your current one."))
    if errors:
        return account_page(request, user, {}, errors, status_code=status.HTTP_400_BAD_REQUEST)

    user.hashed_password = hash_password(password)
    log_activity(db, user, "account.password_changed", f"{user.full_name} changed their password")
    db.commit()

    start_session(request, user)  # keeps this device signed in; every other device is signed out
    background_tasks.add_task(
        send_email, user.email, "Your IconsTrail password was changed",
        f"Hello {user.full_name},\n\nYour IconsTrail password was just changed, and any other devices were signed out.\n\n"
        f"If you didn't do this, use 'Forgot your password?' on the sign-in page and tell your admin.\n\nIconsTrail",
    )
    flash(request, "Your password has been changed. Other devices have been signed out.")
    return redirect("/app/account")


# =====================================================================
# Team management (admins)
# =====================================================================

def admin_only(request: Request, user: User | None):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    return None


def team_member(db: Session, user: User, member_id: int) -> User | None:
    """Someone in the same organisation only."""
    return db.scalar(
        select(User).where(User.id == member_id, User.organisation_id == user.organisation_id)
    )


def not_yourself(request: Request, user: User, member: User) -> bool:
    """Admins can't change their own role or deactivate themselves, so there's always an admin."""
    if member.id == user.id:
        flash_error(request, "You can't change your own role or deactivate yourself. Ask another admin to do it.")
        return False
    return True


@router.get("/app/staff/{member_id}/role")
def role_confirm(request: Request, member_id: int,
                 user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    member = team_member(db, user, member_id)
    if member is None or not member.is_active:
        return redirect("/app/staff")
    if not not_yourself(request, user, member):
        return redirect("/app/staff")

    new_role = "facilitator" if member.role == "admin" else "admin"
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Make {member.full_name} {'an admin' if new_role == 'admin' else 'staff'}?",
        "points": [
            ROLE_DESCRIPTIONS[new_role],
            "The change takes effect straight away, and they'll get an email about it.",
            "You can change it back at any time.",
        ],
        "action": f"/app/staff/{member.id}/role",
        "fields": {"role": new_role},
        "button": f"Make {'admin' if new_role == 'admin' else 'staff'}",
        "cancel": "/app/staff",
    })


@router.post("/app/staff/{member_id}/role")
def role_change(
    request: Request,
    background_tasks: BackgroundTasks,
    member_id: int,
    role: str = Form(""),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    member = team_member(db, user, member_id)
    if member is None or not member.is_active or role not in ROLE_NAMES:
        return redirect("/app/staff")
    if not not_yourself(request, user, member):
        return redirect("/app/staff")

    if member.role != role:
        old = ROLE_NAMES[member.role]
        member.role = role
        log_activity(db, user, "staff.role_changed",
                     f"Changed {member.full_name}'s role from {old} to {ROLE_NAMES[role]}")
        db.commit()
        background_tasks.add_task(
            send_email, member.email, f"Your IconsTrail role is now {ROLE_NAMES[role]}",
            f"Hello {member.full_name},\n\n{user.full_name} changed your role in {user.organisation.name} "
            f"to {ROLE_NAMES[role]}.\n\n{ROLE_DESCRIPTIONS[role]}\n\nIconsTrail",
        )
        flash(request, f"{member.full_name} is now {ROLE_NAMES[role]}.")
    return redirect("/app/staff")


@router.get("/app/staff/{member_id}/deactivate")
def deactivate_confirm(request: Request, member_id: int,
                       user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    member = team_member(db, user, member_id)
    if member is None or not member.is_active:
        return redirect("/app/staff")
    if not not_yourself(request, user, member):
        return redirect("/app/staff")
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Deactivate {member.full_name}?",
        "points": [
            "They'll be signed out straight away and won't be able to sign in.",
            "Everything they recorded (attendance, milestones, changes) stays, with their name on it.",
            "You can reactivate them at any time.",
        ],
        "action": f"/app/staff/{member.id}/deactivate",
        "button": "Deactivate account",
        "cancel": "/app/staff",
        "danger": True,
    })


@router.post("/app/staff/{member_id}/deactivate")
def deactivate(request: Request, member_id: int, csrf_token: str = Form(""),
               user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    member = team_member(db, user, member_id)
    if member is None or not member.is_active:
        return redirect("/app/staff")
    if not not_yourself(request, user, member):
        return redirect("/app/staff")
    member.is_active = False
    log_activity(db, user, "staff.deactivated", f"Deactivated {member.full_name}'s account")
    db.commit()
    flash(request, f"{member.full_name}'s account has been deactivated.")
    return redirect("/app/staff")


@router.post("/app/staff/{member_id}/reactivate")
def reactivate(request: Request, member_id: int, csrf_token: str = Form(""),
               user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    member = team_member(db, user, member_id)
    if member is None or member.is_active:
        return redirect("/app/staff")
    member.is_active = True
    log_activity(db, user, "staff.reactivated", f"Reactivated {member.full_name}'s account")
    db.commit()
    flash(request, f"{member.full_name}'s account has been reactivated.")
    return redirect("/app/staff")


@router.post("/app/staff/invites/{invite_id}/revoke")
def revoke_invite(request: Request, invite_id: int, csrf_token: str = Form(""),
                  user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    invite = db.scalar(
        select(Invitation).where(
            Invitation.id == invite_id,
            Invitation.organisation_id == user.organisation_id,
            Invitation.accepted_at.is_(None),
        )
    )
    if invite is not None:
        log_activity(db, user, "staff.invite_revoked", f"Revoked the invite for {invite.email}")
        db.delete(invite)
        db.commit()
        flash(request, f"The invite for {invite.email} has been revoked.")
    return redirect("/app/staff")