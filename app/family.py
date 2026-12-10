"""Shared rules for the family area, used by the staff pages and the family portal."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, EmailStr

from app.templating import templates

# Stored code -> label people see
RELATIONSHIPS = {
    "parent": "Parent",
    "carer": "Carer",
    "guardian": "Guardian",
    "other": "Other family member",
}
templates.env.globals["relationship_label"] = lambda code: RELATIONSHIPS.get(code, code)

# Family invites last longer than staff invites, because families often reply later
FAMILY_INVITE_DAYS = 14

# Most family members who can be connected to one learner at once (active links plus waiting invites)
MAX_FAMILY_PER_LEARNER = 6

# Change this whenever the consent wording changes, so each record shows which wording was agreed
CONSENT_VERSION = "2026-12"


class FamilyInviteForm(BaseModel):
    email: EmailStr
    relationship_type: Literal["parent", "carer", "guardian", "other"]


def family_name(learner) -> str:
    """The learner's name in everyday order (Ada Lovelace, or their nickname), for families.
    Staff pages keep the formal register order (Lovelace, Ada)."""
    if learner.nickname and (learner.name_preference == "nickname" or not learner.first_name):
        return learner.nickname
    full = " ".join(part for part in (learner.first_name, learner.last_name) if part)
    return full or learner.display_name


templates.env.globals["family_name"] = family_name


def family_invite_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=FAMILY_INVITE_DAYS)


# ---------- Family sign-in sessions ----------
# Kept under their own keys, so a family session can never be mistaken for a staff one.

def start_family_session(request, member) -> None:
    from app.security import session_fingerprint
    request.session.clear()  # a fresh session on every sign-in
    request.session["family_id"] = member.id
    # Changes when the password changes, so other devices are signed out automatically
    request.session["family_pw"] = session_fingerprint(member.hashed_password)


def current_family_member(request, db):
    """The signed-in family member, if their session is still valid and the family area is open."""
    from app.models import FamilyMember
    from app.security import session_fingerprint

    member_id = request.session.get("family_id")
    if member_id is None:
        return None
    member = db.get(FamilyMember, member_id)
    if (
        member is None
        or not member.is_active
        or not member.organisation.family_access
        or request.session.get("family_pw") != session_fingerprint(member.hashed_password)
    ):
        request.session.pop("family_id", None)
        request.session.pop("family_pw", None)
        return None
    return member


# ---------- Upcoming sessions ----------

UPCOMING_DAYS = 60     # how far ahead families can see
UPCOMING_SHOWN = 6     # sessions listed on a child's page


def upcoming_sessions(db, learner, limit: int = UPCOMING_SHOWN):
    """Sessions this learner is expected at in the coming weeks, soonest first.
    Cancelled ones are included and flagged, so families know not to come."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import or_, select

    from app.models import Enrolment, LearningSession

    now = datetime.now(timezone.utc)
    course_ids = select(Enrolment.track_id).where(
        Enrolment.learner_id == learner.id, Enrolment.status == "active"
    )
    return db.scalars(
        select(LearningSession)
        .where(
            LearningSession.organisation_id == learner.organisation_id,
            # Still to come, or started within the last 2 hours (on now)
            LearningSession.starts_at >= now - timedelta(hours=2),
            LearningSession.starts_at < now + timedelta(days=UPCOMING_DAYS),
            # Sessions for their courses, plus sessions open to everyone
            or_(LearningSession.track_id.is_(None), LearningSession.track_id.in_(course_ids)),
        )
        .order_by(LearningSession.starts_at)
        .limit(limit)
    ).all()


def ics_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def session_ics(session, child_name: str) -> str:
    """A calendar file (.ics) that phones and Outlook can add in one tap."""
    from datetime import datetime, timedelta, timezone

    fmt = "%Y%m%dT%H%M%SZ"
    start = session.starts_at.astimezone(timezone.utc)
    end = (session.ends_at or session.starts_at + timedelta(hours=1)).astimezone(timezone.utc)
    org = session.organisation.name
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//IconsTrail//Family area//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:session-{session.id}@iconstrail",
        f"DTSTAMP:{datetime.now(timezone.utc).strftime(fmt)}",
        f"DTSTART:{start.strftime(fmt)}",
        f"DTEND:{end.strftime(fmt)}",
        f"SUMMARY:{ics_escape(f'{child_name}: {session.title}')}",
        f"DESCRIPTION:{ics_escape(f'{org}' + (f' · {session.track.name}' if session.track else ''))}",
    ]
    if session.location:
        lines.append(f"LOCATION:{ics_escape(session.location)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"
