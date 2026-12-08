import hashlib
import secrets
import time as clock
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, Request
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.activity import log_system
from app.config import settings
from app.csrf import check_csrf
from app.database import get_db
from app.models import Attendance, LearningSession
from app.routers.session_pages import MARKS, expected_learners, session_label
from app.templating import UK, templates

router = APIRouter(prefix="/check-in", include_in_schema=False)

DEVICE_COOKIE = "it_device"     # anonymous random marker for this phone
REMEMBER_COOKIE = "it_me"       # which learner this phone belongs to, per organisation
COOKIE_DAYS = 180
MAX_ATTEMPTS = 15               # check-in attempts per phone per minute
remember_signer = URLSafeSerializer(settings.secret_key, salt="checkin-remember")

_attempts: dict[str, list[float]] = {}


# ---------- Helpers ----------

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def open_session(db: Session, token: str) -> LearningSession | None:
    s = db.scalar(select(LearningSession).where(LearningSession.check_in_token == token))
    if s is None or s.is_cancelled or s.check_in_expires_at is None or s.check_in_expires_at <= utc_now():
        return None
    return s


def device_token(request: Request) -> str | None:
    token = request.cookies.get(DEVICE_COOKIE)
    return token if token and len(token) <= 64 else None


def device_hash(token: str) -> str:
    """Only a fingerprint of the cookie is stored, never the cookie itself."""
    return hashlib.sha256(token.encode()).hexdigest()[:32]


def remembered(request: Request) -> dict:
    try:
        data = remember_signer.loads(request.cookies.get(REMEMBER_COOKIE, ""))
        return data if isinstance(data, dict) else {}
    except BadSignature:
        return {}


def too_many_attempts(key: str) -> bool:
    """A simple per-phone limit. Kept in memory, so it resets when the server restarts."""
    now = clock.monotonic()
    recent = [t for t in _attempts.get(key, []) if now - t < 60]
    recent.append(now)
    _attempts[key] = recent
    return len(recent) > MAX_ATTEMPTS


def page(request: Request, state: str, status_code: int = 200, **context):
    response = templates.TemplateResponse(
        request, "checkin.html", {"state": state, "marks": MARKS, **context}, status_code=status_code
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def set_cookies(response, device: str, memory: dict) -> None:
    max_age = COOKIE_DAYS * 24 * 3600
    response.set_cookie(DEVICE_COOKIE, device, max_age=max_age, httponly=True,
                        samesite="lax", secure=settings.session_https_only)
    if memory:
        response.set_cookie(REMEMBER_COOKIE, remember_signer.dumps(memory), max_age=max_age,
                            httponly=True, samesite="lax", secure=settings.session_https_only)
    else:
        response.delete_cookie(REMEMBER_COOKIE)


# ---------- The check-in page ----------

@router.get("/{token}")
def check_in_page(request: Request, token: str, choose: int = 0, db: Session = Depends(get_db)):
    s = open_session(db, token)
    if s is None:
        return page(request, "closed", status_code=404)

    learners = expected_learners(db, s)
    marks = {a.learner_id: a for a in s.attendances}

    me = None
    if not choose:
        my_id = remembered(request).get(str(s.organisation_id))
        me = next((l for l in learners if l.id == my_id), None)

    response = page(request, "remembered" if me else "choose",
                    s=s, token=token, learners=learners, marks=marks, me=me)
    set_cookies(response, device_token(request) or secrets.token_urlsafe(24), remembered(request))
    return response


@router.post("/{token}")
def check_in_submit(
    request: Request,
    token: str,
    learner_id: int = Form(0),
    remember: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)
    s = open_session(db, token)
    if s is None:
        return page(request, "closed", status_code=404)

    device = device_token(request) or secrets.token_urlsafe(24)
    phone = device_hash(device)
    learners = expected_learners(db, s)
    marks = {a.learner_id: a for a in s.attendances}

    if too_many_attempts(phone):
        return page(request, "choose", status_code=429, s=s, token=token, learners=learners, marks=marks,
                    error="Too many attempts from this phone. Please wait a minute, or ask a member of staff.")

    learner = next((l for l in learners if l.id == learner_id), None)
    if learner is None:
        return page(request, "choose", status_code=400, s=s, token=token, learners=learners, marks=marks,
                    error="Tap your name from the list.")

    memory = remembered(request)
    if remember:
        memory[str(s.organisation_id)] = learner.id
    else:
        memory.pop(str(s.organisation_id), None)

    existing = marks.get(learner.id)
    already = existing is not None
    if not already:
        late_from = s.starts_at + timedelta(minutes=s.organisation.late_after_minutes)
        status = "late" if utc_now() > late_from else "present"
        attendance = Attendance(session_id=s.id, learner_id=learner.id, status=status,
                                method="qr", device_hash=phone)
        db.add(attendance)
        log_system(db, s.organisation_id, "attendance.checked_in",
                   f"Checked in by QR as {MARKS[status].lower()} for {session_label(s)}",
                   learner=learner, track=s.track)
        try:
            db.commit()
            existing = attendance
        except IntegrityError:
            # Two taps arrived at the same moment: the first one won, so treat this as already done
            db.rollback()
            existing = db.scalar(select(Attendance).where(
                Attendance.session_id == s.id, Attendance.learner_id == learner.id))
            already = True

    when = (existing.updated_at or existing.checked_in_at).astimezone(UK).strftime("%H:%M")
    response = page(request, "done", s=s, token=token, learner=learner, mark=existing,
                    already=already, when=when)
    set_cookies(response, device, memory)
    return response