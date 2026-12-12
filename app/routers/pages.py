from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, status
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.invites import hash_token, invite_expiry, is_expired, new_token
from app.legal import TERMS_VERSION
from app.mailer import send_email
from app.models import Invitation, Organisation, User
from app.routers.auth import unique_slug
from app.schemas import InviteCreate, SignupRequest
from app.security import hash_password, session_fingerprint, verify_password
from app.templating import templates

router = APIRouter(include_in_schema=False)

LABELS = {
    "organisation_name": "Organisation name",
    "full_name": "Your full name",
    "email": "Email address",
    "password": "Password",
    "role": "Role",
}
ROLE_NAMES = {"admin": "Admin", "facilitator": "Staff"}
templates.env.globals["role_name"] = lambda role: ROLE_NAMES.get(role, role)


def redirect(url: str) -> RedirectResponse:
    # 303 tells the browser to load the next page with GET, so refreshing never resubmits the form
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


def friendly(field: str, message: str) -> str:
    message = message.removeprefix("Value error, ")
    return f"{LABELS.get(field, 'This field')}: {message}"


def start_session(request: Request, user: User) -> None:
    request.session.clear()  # a fresh session on every sign-in
    request.session["user_id"] = user.id
    # Changes when the password changes, so other devices are signed out automatically
    request.session["pw"] = session_fingerprint(user.hashed_password)


def password_errors(password: str, confirm: str) -> list[tuple[str, str]]:
    errors = []
    if len(password) < 8:
        errors.append(("password", "Password: use at least 8 characters."))
    elif len(password) > 128:
        errors.append(("password", "Password: use 128 characters or fewer."))
    if password != confirm:
        errors.append(("confirm_password", "The two passwords do not match."))
    return errors


def forbidden(request: Request, user: User):
    return templates.TemplateResponse(
        request, "forbidden.html", {"user": user},
        status_code=status.HTTP_403_FORBIDDEN,
    )


def _preview_dates() -> dict:
    """Thursdays for the homepage preview card, so its example dates never look stale."""
    from datetime import timedelta
    from app.analytics import uk_today
    today = uk_today()
    nxt = today + timedelta(days=(3 - today.weekday()) % 7 or 7)
    past = [nxt - timedelta(weeks=n) for n in (1, 2, 3)]
    return {
        "next": f"Thursday {nxt.day} {nxt:%B}",
        "past": [f"Thu {d.day} {d:%b}" for d in past],
    }


@router.get("/")
def home(request: Request, user: User | None = Depends(get_optional_user)):
    return templates.TemplateResponse(request, "home.html", {"user": user, "preview": _preview_dates()})


# ---------- Sign up ----------

@router.get("/signup")
def signup_form(request: Request, user: User | None = Depends(get_optional_user)):
    if user:
        return redirect("/app")
    return templates.TemplateResponse(request, "signup.html", {"values": {}, "errors": []})


@router.post("/signup")
def signup_submit(
    request: Request,
    organisation_name: str = Form(""),
    full_name: str = Form(""),
    email: str = Form(""),
    password: str = Form(""),
    confirm_password: str = Form(""),
    accept_terms: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)

    values = {
        "organisation_name": organisation_name.strip(),
        "full_name": full_name.strip(),
        "email": email.strip(),
    }
    errors: list[tuple[str, str]] = []

    data = None
    try:
        data = SignupRequest(**values, password=password)
    except ValidationError as exc:
        for err in exc.errors():
            field = str(err["loc"][0]) if err["loc"] else "form"
            errors.append((field, friendly(field, err["msg"])))

    if password != confirm_password:
        errors.append(("confirm_password", "The two passwords do not match."))
    if not accept_terms:
        errors.append(("accept_terms", "Terms: tick the box to agree to the terms of use."))

    if data and not errors:
        if db.scalar(select(User.id).where(User.email == data.email.lower())):
            errors.append(("email", "An account with this email already exists. Try signing in instead."))

    if errors:
        return templates.TemplateResponse(
            request, "signup.html", {"values": {**values, "accept_terms": accept_terms}, "errors": errors},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    organisation = Organisation(
        name=data.organisation_name,
        slug=unique_slug(db, data.organisation_name),
        terms_accepted_at=datetime.now(timezone.utc),  # record of who agreed, when, and to which version
        terms_version=TERMS_VERSION,
    )
    user = User(
        organisation=organisation,
        email=data.email.lower(),
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        role="admin",  # whoever creates the organisation is its admin
    )
    db.add_all([organisation, user])
    db.commit()

    start_session(request, user)
    return redirect("/app")


# ---------- Sign in and out ----------

@router.get("/login")
def login_form(request: Request, user: User | None = Depends(get_optional_user)):
    if user:
        return redirect("/app")
    return templates.TemplateResponse(request, "login.html", {"values": {}, "errors": []})


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)

    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not user.is_active or not verify_password(password, user.hashed_password):
        return templates.TemplateResponse(
            request, "login.html",
            {"values": {"email": email.strip()},
             "errors": [("email", "The email or password is incorrect.")]},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    start_session(request, user)
    return redirect("/app")


@router.post("/logout")
def logout(request: Request, csrf_token: str = Form("")):
    check_csrf(request, csrf_token)
    request.session.clear()
    return redirect("/")


# ---------- Signed-in area ----------

@router.get("/app")
def app_home(request: Request, user: User | None = Depends(get_optional_user)):
    if user is None:
        return redirect("/login")
    return templates.TemplateResponse(request, "app_home.html", {"user": user})


# ---------- Team and invitations (admin only) ----------

def staff_page(request, db, user, values=None, errors=None, invite_link=None, status_code=200):
    staff = db.scalars(
        select(User)
        .where(User.organisation_id == user.organisation_id)
        .order_by(User.is_active.desc(), User.full_name)
    ).all()
    pending = db.scalars(
        select(Invitation)
        .where(
            Invitation.organisation_id == user.organisation_id,
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > datetime.now(timezone.utc),
        )
        .order_by(Invitation.created_at.desc())
    ).all()
    return templates.TemplateResponse(
        request, "staff.html",
        {"user": user, "staff": staff, "pending": pending,
         "values": values or {}, "errors": errors or [], "invite_link": invite_link},
        status_code=status_code,
    )


@router.get("/app/staff")
def staff_list(request: Request, user: User | None = Depends(get_optional_user),
               db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    return staff_page(request, db, user)


@router.post("/app/staff/invite")
def staff_invite(
    request: Request,
    background_tasks: BackgroundTasks,
    email: str = Form(""),
    role: str = Form("facilitator"),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    check_csrf(request, csrf_token)

    values = {"email": email.strip(), "role": role}
    errors: list[tuple[str, str]] = []

    data = None
    try:
        data = InviteCreate(email=values["email"], role=role)
    except ValidationError as exc:
        for err in exc.errors():
            field = str(err["loc"][0]) if err["loc"] else "form"
            errors.append((field, friendly(field, err["msg"])))

    if data and db.scalar(select(User.id).where(User.email == data.email.lower())):
        errors.append(("email", "Someone with this email already has an IconsTrail account."))

    if errors:
        return staff_page(request, db, user, values, errors, status_code=400)

    email_lower = data.email.lower()
    # Replace any earlier unused invite for this person, so only the newest link works
    db.execute(
        delete(Invitation).where(
            Invitation.organisation_id == user.organisation_id,
            Invitation.email == email_lower,
            Invitation.accepted_at.is_(None),
        )
    )

    token = new_token()
    db.add(Invitation(
        organisation_id=user.organisation_id,
        email=email_lower,
        role=data.role,
        token_hash=hash_token(token),
        invited_by_id=user.id,
        expires_at=invite_expiry(),
    ))

    from app.activity import log_activity  # local import keeps pages.py free of circular imports
    log_activity(db, user, "staff.invited", f"Invited {email_lower} as {ROLE_NAMES[data.role]}")
    db.commit()

    link = f"{settings.base_url.rstrip('/')}/invite/{token}"
    background_tasks.add_task(
        send_email,
        email_lower,
        f"You're invited to join {user.organisation.name} on IconsTrail",
        f"Hello,\n\n"
        f"{user.full_name} has invited you to join {user.organisation.name} on IconsTrail "
        f"as {ROLE_NAMES[data.role]}.\n\n"
        f"Use this link to set up your account. It works once and expires in 7 days:\n\n"
        f"{link}\n\n"
        f"IconsTrail",
    )
    # The link is also shown on screen as a backup, in case the email lands in spam
    return staff_page(request, db, user, invite_link=link)


# ---------- Accepting an invitation (public, via the link) ----------

def find_invitation(db: Session, token: str) -> Invitation | None:
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == hash_token(token)))
    if invitation is None or invitation.accepted_at is not None or is_expired(invitation.expires_at):
        return None
    return invitation


@router.get("/invite/{token}")
def invite_form(request: Request, token: str, db: Session = Depends(get_db)):
    invitation = find_invitation(db, token)
    if invitation is None:
        return templates.TemplateResponse(request, "invite_invalid.html", status_code=404)
    return templates.TemplateResponse(
        request, "invite_accept.html",
        {"invitation": invitation, "token": token, "values": {}, "errors": []},
    )


@router.post("/invite/{token}")
def invite_accept(
    request: Request,
    token: str,
    full_name: str = Form(""),
    password: str = Form(""),
    confirm_password: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)
    invitation = find_invitation(db, token)
    if invitation is None:
        return templates.TemplateResponse(request, "invite_invalid.html", status_code=404)

    values = {"full_name": full_name.strip()}
    errors: list[tuple[str, str]] = []
    if not values["full_name"]:
        errors.append(("full_name", "Your full name: enter your name."))
    elif len(values["full_name"]) > 200:
        errors.append(("full_name", "Your full name: use 200 characters or fewer."))
    errors += password_errors(password, confirm_password)

    if db.scalar(select(User.id).where(User.email == invitation.email)):
        errors.append(("full_name", "An account with this email already exists. Try signing in instead."))

    if errors:
        return templates.TemplateResponse(
            request, "invite_accept.html",
            {"invitation": invitation, "token": token, "values": values, "errors": errors},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    user = User(
        organisation_id=invitation.organisation_id,
        email=invitation.email,
        full_name=values["full_name"],
        hashed_password=hash_password(password),
        role=invitation.role,  # the admin chose this, not the person accepting
    )
    invitation.accepted_at = datetime.now(timezone.utc)
    db.add(user)
    db.flush()

    from app.activity import log_activity
    log_activity(db, user, "staff.joined", f"{user.full_name} joined as {ROLE_NAMES[user.role]}")
    db.commit()

    start_session(request, user)
    return redirect("/app")