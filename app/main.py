from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.database import get_db
from app.headers import SecurityHeadersMiddleware
from app.routers import (
    account,
    attendance_pages,
    auth,
    certificate_pages,
    checkin,
    checkin_pages,
    course_pages,
    dashboard,
    dashboard_pages,
    family_admin,
    family_pages,
    learner_pages,
    legal_pages,
    learners,
    org_settings,
    pages,
    session_pages,
    sessions,
    settings_pages,
    tracks,
)

BASE_DIR = Path(__file__).resolve().parent

# The interactive API pages (/docs) are only shown on your computer, not in production
app = FastAPI(
    title="IconsTrail",
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

# Serve logos, icons, CSS and other files from app/static
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=settings.session_https_only,
)
app.add_middleware(SecurityHeadersMiddleware)

# Web pages
app.include_router(legal_pages.router)      # privacy notice, terms, accessibility statement
app.include_router(pages.router)            # home, sign up, sign in, team list, invites
app.include_router(settings_pages.router)   # your account, team management
app.include_router(org_settings.router)     # organisation settings (admins)
app.include_router(org_settings.logo_router)  # public organisation logo image
app.include_router(account.router)          # forgot and reset password
app.include_router(dashboard_pages.router)  # impact dashboard and PDF report
app.include_router(attendance_pages.router)  # attendance across learners and sessions
# Certificates go before learner pages: /app/learners/.../certificate would otherwise match a learner route
app.include_router(certificate_pages.router)  # certificates and the public /verify page
app.include_router(family_admin.router)     # family access for one learner (admins)
app.include_router(family_admin.families_router)  # all family accounts and consent records (admins)
app.include_router(learner_pages.router)    # learner register, profile, enrolments
app.include_router(course_pages.router)     # courses and milestones
app.include_router(session_pages.router)    # sessions, register, QR check-in
app.include_router(checkin_pages.router)    # public phone check-in page (/check-in/...)
app.include_router(family_pages.router)     # family portal for parents and carers (/family/...)

# JSON API
app.include_router(auth.router)
app.include_router(tracks.router)
app.include_router(learners.router)
app.include_router(sessions.router)
app.include_router(checkin.router)          # under /api/check-in/...
app.include_router(dashboard.router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"database": "ok"}