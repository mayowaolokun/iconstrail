from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.models import Organisation, User
from app.routers.auth import unique_slug
from app.schemas import SignupRequest
from app.security import hash_password, verify_password
from app.templating import templates

router = APIRouter(include_in_schema=False)

LABELS = {
    "organisation_name": "Organisation name",
    "full_name": "Your full name",
    "email": "Email address",
    "password": "Password",
}


def redirect(url: str) -> RedirectResponse:
    # 303 tells the browser to load the next page with GET, so refreshing never resubmits the form
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


def friendly(field: str, message: str) -> str:
    message = message.removeprefix("Value error, ")
    return f"{LABELS.get(field, 'This field')}: {message}"


def start_session(request: Request, user: User) -> None:
    request.session.clear()  # a fresh session on every sign-in
    request.session["user_id"] = user.id


@router.get("/")
def home(request: Request, user: User | None = Depends(get_optional_user)):
    return templates.TemplateResponse(request, "home.html", {"user": user})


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

    if data and not errors:
        if db.scalar(select(User.id).where(User.email == data.email.lower())):
            errors.append(("email", "An account with this email already exists. Try signing in instead."))

    if errors:
        return templates.TemplateResponse(
            request, "signup.html", {"values": values, "errors": errors},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    organisation = Organisation(
        name=data.organisation_name,
        slug=unique_slug(db, data.organisation_name),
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