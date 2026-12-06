import hashlib

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.csrf import check_csrf
from app.database import get_db
from app.mailer import send_email
from app.models import User
from app.routers.pages import password_errors, redirect, start_session
from app.security import hash_password
from app.templating import templates

router = APIRouter(include_in_schema=False)

RESET_MAX_AGE = 60 * 60  # 1 hour, in seconds
serializer = URLSafeTimedSerializer(settings.secret_key, salt="password-reset")


def password_fingerprint(user: User) -> str:
    # Changes whenever the password changes, which makes each reset link single use
    return hashlib.sha256(user.hashed_password.encode()).hexdigest()[:16]


def make_reset_token(user: User) -> str:
    return serializer.dumps({"uid": user.id, "fp": password_fingerprint(user)})


def user_from_reset_token(db: Session, token: str) -> User | None:
    try:
        data = serializer.loads(token, max_age=RESET_MAX_AGE)
    except BadSignature:  # also covers expired tokens
        return None
    user = db.get(User, data.get("uid"))
    if user is None or not user.is_active or data.get("fp") != password_fingerprint(user):
        return None
    return user


# ---------- Ask for a reset link ----------

@router.get("/forgot-password")
def forgot_form(request: Request):
    return templates.TemplateResponse(
        request, "forgot_password.html", {"values": {}, "errors": [], "sent": False}
    )


@router.post("/forgot-password")
def forgot_submit(
    request: Request,
    background_tasks: BackgroundTasks,
    email: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)
    email = email.strip()

    if not email or "@" not in email:
        return templates.TemplateResponse(
            request, "forgot_password.html",
            {"values": {"email": email}, "sent": False,
             "errors": [("email", "Email address: enter the email you sign in with.")]},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    user = db.scalar(select(User).where(User.email == email.lower()))
    if user and user.is_active:
        link = f"{settings.base_url.rstrip('/')}/reset-password/{make_reset_token(user)}"
        background_tasks.add_task(
            send_email,
            user.email,
            "Reset your IconsTrail password",
            f"Hello {user.full_name},\n\n"
            f"Use this link to choose a new password. It works once and expires in 1 hour:\n\n"
            f"{link}\n\n"
            f"If you didn't ask for this, you can ignore this email and your password will stay the same.\n\n"
            f"IconsTrail",
        )

    # The same response whether or not the account exists
    return templates.TemplateResponse(
        request, "forgot_password.html", {"values": {}, "errors": [], "sent": True}
    )


# ---------- Choose a new password ----------

@router.get("/reset-password/{token}")
def reset_form(request: Request, token: str, db: Session = Depends(get_db)):
    if user_from_reset_token(db, token) is None:
        return templates.TemplateResponse(request, "reset_invalid.html", status_code=404)
    return templates.TemplateResponse(
        request, "reset_password.html", {"token": token, "values": {}, "errors": []}
    )


@router.post("/reset-password/{token}")
def reset_submit(
    request: Request,
    token: str,
    password: str = Form(""),
    confirm_password: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)
    user = user_from_reset_token(db, token)
    if user is None:
        return templates.TemplateResponse(request, "reset_invalid.html", status_code=404)

    errors = password_errors(password, confirm_password)
    if errors:
        return templates.TemplateResponse(
            request, "reset_password.html",
            {"token": token, "values": {}, "errors": errors},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    user.hashed_password = hash_password(password)
    db.commit()

    start_session(request, user)
    return redirect("/app")