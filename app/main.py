from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.database import get_db
from app.routers import auth, checkin, dashboard, learners, sessions, tracks

app = FastAPI(title="IconsTrail")

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=settings.session_https_only,
)

app.include_router(auth.router)
app.include_router(tracks.router)
app.include_router(learners.router)
app.include_router(sessions.router)
app.include_router(checkin.router)
app.include_router(dashboard.router)


@app.get("/")
def home():
    return {"message": "Welcome to IconsTrail"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"database": "ok"}