from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.database import get_db
from app.routers import (
    account,
    auth,
    checkin,
    checkin_pages,
    course_pages,
    dashboard,
    dashboard_pages,
    learner_pages,
    learners,
    pages,
    session_pages,
    sessions,
    settings_pages,
    tracks,
)

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="IconsTrail")

# Serve logos, icons, CSS and other files from app/static
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=settings.session_https_only,
)

# Web pages
app.include_router(pages.router)            # home, sign up, sign in, team list, invites
app.include_router(settings_pages.router)   # your account, team management
app.include_router(account.router)          # forgot and reset password
app.include_router(dashboard_pages.router)  # impact dashboard
app.include_router(learner_pages.router)    # learner register, profile, enrolments
app.include_router(course_pages.router)     # courses and milestones
app.include_router(session_pages.router)    # sessions, register, QR check-in
app.include_router(checkin_pages.router)    # public phone check-in page (/check-in/...)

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