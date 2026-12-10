"""The family portal: parents and carers accept an invite, sign in and see their own children only."""
import hashlib
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.activity import log_family
from app.config import settings
from app.csrf import check_csrf
from app.database import get_db
from app.family import (
    CONSENT_VERSION,
    RELATIONSHIPS,
    current_family_member,
    family_name,
    UPCOMING_DAYS,
    session_ics,
    start_family_session,
    upcoming_sessions,
)
from app.invites import hash_token, is_expired
from app.mailer import send_email
from app.models import (
    Attendance,
    Certificate,
    Enrolment,
    FamilyInvite,
    FamilyLink,
    FamilyMember,
    Learner,
    LearningSession,
    MilestoneProgress,
)
from app.routers.pages import password_errors, redirect
from app.security import hash_password, verify_password
from app.templating import templates, words

router = APIRouter(prefix="/family", include_in_schema=False)

RESET_MAX_AGE = 60 * 60  # 1 hour, in seconds
reset_serializer = URLSafeTimedSerializer(settings.secret_key, salt="family-password-reset")
ATTENDANCE_SHOWN = 20     # latest register marks shown to families
MARK_LABELS = {"present": "Present", "late": "Late", "absent": "Absent"}


# ---------- Helpers ----------

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def message_page(request, heading: str, paragraphs: list[str], link=None, status_code=200, family=None):
    """A simple page for dead ends: invalid links, closed family areas and so on."""
    return templates.TemplateResponse(request, "family_message.html", {
        "family": family, "heading": heading, "paragraphs": paragraphs, "link": link,
    }, status_code=status_code)


def children_of(db: Session, member: FamilyMember) -> list[tuple[FamilyLink, Learner]]:
    """The learners this family member can currently see, in name order."""
    return db.execute(
        select(FamilyLink, Learner)
        .join(Learner, FamilyLink.learner_id == Learner.id)
        .where(
            FamilyLink.family_member_id == member.id,
            FamilyLink.is_active.is_(True),
            Learner.is_active.is_(True),
            Learner.organisation_id == member.organisation_id,
        )
        .order_by(Learner.first_name, Learner.nickname)
    ).all()


def consent_points(org, child: str, relationship_type: str) -> list[str]:
    """The wording agreed to. Change CONSENT_VERSION in app/family.py whenever this changes."""
    shown = []
    if org.family_show_progress:
        shown.append("progress and milestones")
    if org.family_show_attendance:
        shown.append("attendance")
    if org.family_show_certificates:
        shown.append(f"completed {words(org)['courses']}")
    what = ", ".join(shown[:-1]) + f" and {shown[-1]}" if len(shown) > 1 else (shown[0] if shown else "basic details")
    relation = RELATIONSHIPS.get(relationship_type, "family member").lower()
    return [
        f"I am {child}'s {relation} and I'm responsible for them.",
        f"{org.name} will show me {child}'s {what} in the family area.",
        "I'll keep my password private and won't share my sign-in with anyone else.",
        f"I can ask {org.name} to end my access at any time, and {org.name} can end it too.",
    ]


# ---------- Accepting an invite ----------

def find_family_invite(db: Session, token: str) -> FamilyInvite | None:
    invite = db.scalar(select(FamilyInvite).where(FamilyInvite.token_hash == hash_token(token)))
    if invite is None or invite.accepted_at is not None or is_expired(invite.expires_at):
        return None
    return invite


def invite_problem(request, db, invite):
    """A page explaining why this invite can't be used, or None if it's fine."""
    if invite is None:
        return message_page(request, "This invite link is not valid", [
            "It may have expired (links last 14 days), already been used, or been replaced by a newer invite.",
            "Ask the organisation to send you a new link.",
        ], link=("/family/login", "Already set up? Sign in"), status_code=404)
    org = invite.learner.organisation
    if not org.family_access or not invite.learner.is_active:
        return message_page(request, "The family area isn't available", [
            f"{org.name} isn't using the family area at the moment, so this invite can't be accepted.",
            f"Contact {org.contact_email} if you have questions." if org.contact_email
            else "Contact the organisation if you have questions.",
        ], status_code=403)
    return None


def invite_context(db, invite, token, values=None, errors=None):
    org = invite.learner.organisation
    existing = db.scalar(
        select(FamilyMember).where(
            FamilyMember.organisation_id == invite.organisation_id,
            FamilyMember.email == invite.email,
        )
    )
    child = family_name(invite.learner)
    return {
        "family": None,
        "invite": invite,
        "org": org,
        "token": token,
        "child": child,
        "existing": existing,
        "points": consent_points(org, child, invite.relationship_type),
        "values": values or {},
        "errors": errors or [],
    }


@router.get("/invite/{token}")
def family_invite_form(request: Request, token: str, db: Session = Depends(get_db)):
    invite = find_family_invite(db, token)
    if (problem := invite_problem(request, db, invite)) is not None:
        return problem
    ctx = invite_context(db, invite, token)
    if ctx["existing"] is not None and not ctx["existing"].is_active:
        return message_page(request, "This account is closed", [
            f"The family account for {invite.email} has been closed, so this invite can't be used.",
            "Contact the organisation if you think this is a mistake.",
        ], status_code=403)
    return templates.TemplateResponse(request, "family_invite.html", ctx)


@router.post("/invite/{token}")
def family_invite_accept(
    request: Request,
    token: str,
    full_name: str = Form(""),
    password: str = Form(""),
    confirm_password: str = Form(""),
    consent: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)
    invite = find_family_invite(db, token)
    if (problem := invite_problem(request, db, invite)) is not None:
        return problem
    ctx = invite_context(db, invite, token)
    member = ctx["existing"]
    if member is not None and not member.is_active:
        return redirect(f"/family/invite/{token}")

    values = {"full_name": full_name.strip()}
    errors: list[tuple[str, str]] = []
    if member is None:
        if not values["full_name"]:
            errors.append(("full_name", "Your full name: enter your name."))
        elif len(values["full_name"]) > 200:
            errors.append(("full_name", "Your full name: use 200 characters or fewer."))
        errors += password_errors(password, confirm_password)
    elif not verify_password(password, member.hashed_password):
        errors.append(("password", "Password: this isn't the password for your family account."))
    if not consent:
        errors.append(("consent", "Consent: tick the box to confirm you agree."))

    if errors:
        ctx.update(values=values, errors=errors)
        return templates.TemplateResponse(request, "family_invite.html", ctx,
                                          status_code=status.HTTP_400_BAD_REQUEST)

    now = utc_now()
    if member is None:
        member = FamilyMember(
            organisation_id=invite.organisation_id,
            email=invite.email,
            full_name=values["full_name"],
            hashed_password=hash_password(password),
        )
        db.add(member)
        db.flush()  # gives the account an id before it's linked
        log_family(db, member, "family.joined", f"{member.full_name} set up a family account")

    learner = invite.learner
    link = db.scalar(
        select(FamilyLink).where(FamilyLink.family_member_id == member.id, FamilyLink.learner_id == learner.id)
    )
    if link is None:
        link = FamilyLink(family_member_id=member.id, learner_id=learner.id, created_by_id=invite.invited_by_id)
        db.add(link)
    else:
        # They had access before and it was ended: bring it back with fresh consent
        link.is_active = True
        link.ended_at = link.ended_by_id = None
    link.relationship_type = invite.relationship_type
    link.consent_at = now
    link.consent_name = member.full_name
    link.consent_version = CONSENT_VERSION

    invite.accepted_at = now
    member.last_login_at = now
    relation = RELATIONSHIPS.get(invite.relationship_type, invite.relationship_type).lower()
    log_family(db, member, "family.consent",
               f"{member.full_name} ({relation}) gave consent and joined the family area "
               f"(wording {CONSENT_VERSION})", learner=learner)
    db.commit()

    start_family_session(request, member)
    request.session["flash"] = f"Welcome. You can now see {family_name(learner)}'s information."
    return redirect(f"/family/children/{learner.id}")


# ---------- Sign in and out ----------

@router.get("/login")
def family_login_form(request: Request, db: Session = Depends(get_db)):
    if current_family_member(request, db):
        return redirect("/family")
    return templates.TemplateResponse(request, "family_login.html", {
        "family": None, "values": {}, "errors": [], "message": request.session.pop("flash", None),
    })


def finish_login(request: Request, db: Session, member: FamilyMember):
    member.last_login_at = utc_now()
    db.commit()
    start_family_session(request, member)
    return redirect("/family")


@router.post("/login")
def family_login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    check_csrf(request, csrf_token)
    email_lower = email.strip().lower()

    # The same email can have an account at more than one organisation
    candidates = db.scalars(
        select(FamilyMember).where(FamilyMember.email == email_lower, FamilyMember.is_active.is_(True))
    ).all()
    matches = [m for m in candidates if verify_password(password, m.hashed_password)]
    open_matches = [m for m in matches if m.organisation.family_access]

    def failed(message: str):
        return templates.TemplateResponse(request, "family_login.html", {
            "family": None, "values": {"email": email.strip()}, "errors": [("email", message)],
        }, status_code=status.HTTP_400_BAD_REQUEST)

    if not matches:
        return failed("The email or password is incorrect.")
    if not open_matches:
        return failed("Your organisation isn't using the family area at the moment.")
    if len(open_matches) == 1:
        return finish_login(request, db, open_matches[0])

    # More than one organisation: ask which one, remembering only the accounts that passed
    request.session["family_choose"] = [m.id for m in open_matches]
    return templates.TemplateResponse(request, "family_choose.html", {"family": None, "accounts": open_matches})


@router.post("/login/choose")
def family_login_choose(request: Request, member_id: int = Form(0), csrf_token: str = Form(""),
                        db: Session = Depends(get_db)):
    check_csrf(request, csrf_token)
    allowed = request.session.pop("family_choose", [])
    member = db.get(FamilyMember, member_id) if member_id in allowed else None
    if member is None or not member.is_active or not member.organisation.family_access:
        return redirect("/family/login")
    return finish_login(request, db, member)


@router.post("/logout")
def family_logout(request: Request, csrf_token: str = Form("")):
    check_csrf(request, csrf_token)
    request.session.clear()
    return redirect("/family/login")


# ---------- Forgotten password ----------

def password_fingerprint(member: FamilyMember) -> str:
    # Changes whenever the password changes, which makes each reset link single use
    return hashlib.sha256(member.hashed_password.encode()).hexdigest()[:16]


def member_from_reset_token(db: Session, token: str) -> FamilyMember | None:
    try:
        data = reset_serializer.loads(token, max_age=RESET_MAX_AGE)
    except BadSignature:  # also covers expired links
        return None
    member = db.get(FamilyMember, data.get("fid"))
    if member is None or not member.is_active or data.get("fp") != password_fingerprint(member):
        return None
    return member


@router.get("/forgot-password")
def family_forgot_form(request: Request):
    return templates.TemplateResponse(request, "family_forgot.html",
                                      {"family": None, "values": {}, "errors": [], "sent": False})


@router.post("/forgot-password")
def family_forgot_submit(request: Request, background_tasks: BackgroundTasks, email: str = Form(""),
                         csrf_token: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf_token)
    email = email.strip()
    if not email or "@" not in email:
        return templates.TemplateResponse(request, "family_forgot.html", {
            "family": None, "values": {"email": email}, "sent": False,
            "errors": [("email", "Email address: enter the email you sign in with.")],
        }, status_code=status.HTTP_400_BAD_REQUEST)

    # One email per account; a parent with accounts at two organisations gets two links
    for member in db.scalars(
        select(FamilyMember).where(FamilyMember.email == email.lower(), FamilyMember.is_active.is_(True))
    ):
        token = reset_serializer.dumps({"fid": member.id, "fp": password_fingerprint(member)})
        link = f"{settings.base_url.rstrip('/')}/family/reset-password/{token}"
        background_tasks.add_task(
            send_email,
            member.email,
            f"Reset your family area password for {member.organisation.name}",
            f"Hello {member.full_name},\n\n"
            f"Use this link to choose a new password for the {member.organisation.name} family area. "
            f"It works once and expires in 1 hour:\n\n{link}\n\n"
            f"If you didn't ask for this, you can ignore this email and your password will stay the same.\n\n"
            f"{member.organisation.name}",
        )
    # The same response whether or not an account exists
    return templates.TemplateResponse(request, "family_forgot.html",
                                      {"family": None, "values": {}, "errors": [], "sent": True})


def reset_invalid(request):
    return message_page(request, "This reset link is not valid",
                        ["It may have expired (links last 1 hour) or already been used."],
                        link=("/family/forgot-password", "Send a new link"), status_code=404)


@router.get("/reset-password/{token}")
def family_reset_form(request: Request, token: str, db: Session = Depends(get_db)):
    if member_from_reset_token(db, token) is None:
        return reset_invalid(request)
    return templates.TemplateResponse(request, "family_reset.html",
                                      {"family": None, "token": token, "values": {}, "errors": []})


@router.post("/reset-password/{token}")
def family_reset_submit(request: Request, token: str, password: str = Form(""),
                        confirm_password: str = Form(""), csrf_token: str = Form(""),
                        db: Session = Depends(get_db)):
    check_csrf(request, csrf_token)
    member = member_from_reset_token(db, token)
    if member is None:
        return reset_invalid(request)
    errors = password_errors(password, confirm_password)
    if errors:
        return templates.TemplateResponse(request, "family_reset.html", {
            "family": None, "token": token, "values": {}, "errors": errors,
        }, status_code=status.HTTP_400_BAD_REQUEST)

    member.hashed_password = hash_password(password)
    if not member.organisation.family_access:
        db.commit()
        return message_page(request, "Password saved", [
            "Your new password is saved, but the family area is turned off at the moment, so you can't sign in yet.",
        ])
    return finish_login(request, db, member)


# ---------- Signed-in family pages ----------

@router.get("")
def family_home(request: Request, db: Session = Depends(get_db)):
    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    children = children_of(db, member)
    if len(children) == 1:
        return redirect(f"/family/children/{children[0][1].id}")
    # Each child's next session, shown on their card
    next_sessions = {
        child.id: next((s for s in upcoming_sessions(db, child, limit=3) if not s.is_cancelled), None)
        for _, child in children
    }
    return templates.TemplateResponse(request, "family_home.html", {
        "family": member, "children": children, "next_sessions": next_sessions,
        "message": request.session.pop("flash", None),
    })


@router.get("/children/{learner_id}")
def family_child(request: Request, learner_id: int, db: Session = Depends(get_db)):
    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    children = children_of(db, member)
    found = next(((link, child) for link, child in children if child.id == learner_id), None)
    if found is None:
        # Not their child, or access has ended: say the same thing either way
        return message_page(request, "Page not found", [
            "You can only see children connected to your account.",
        ], link=("/family", "Back to the family area"), status_code=404, family=member)
    link, learner = found
    org = member.organisation

    # Only load what this organisation has chosen to show families
    progress, completed = [], []
    if org.family_show_progress or org.family_show_certificates:
        done = {
            p.milestone_id: p
            for p in db.scalars(select(MilestoneProgress).where(MilestoneProgress.learner_id == learner.id))
        }
        enrolments = db.scalars(
            select(Enrolment)
            .where(Enrolment.learner_id == learner.id, Enrolment.status.in_(["active", "completed"]))
            .order_by(Enrolment.enrolled_at)
        ).all()
        for e in enrolments:
            milestones = [m for m in e.track.milestones if m.is_active]
            done_count = sum(1 for m in milestones if m.id in done)
            item = {
                "enrolment": e,
                "course": e.track,
                "milestones": milestones,
                "done": done,
                "done_count": done_count,
                "total": len(milestones),
                "percent": round(done_count / len(milestones) * 100) if milestones else 0,
            }
            if e.status == "completed":
                # Only valid (not revoked) certificates are shown to families
                item["certificate"] = db.scalar(
                    select(Certificate).where(Certificate.enrolment_id == e.id, Certificate.revoked_at.is_(None))
                ) if org.family_show_certificates else None
                completed.append(item)
            else:
                progress.append(item)

    attendance, attended, marked = [], 0, 0
    if org.family_show_attendance:
        not_cancelled = LearningSession.is_cancelled.is_(False)
        attendance = db.execute(
            select(Attendance, LearningSession)
            .join(LearningSession, Attendance.session_id == LearningSession.id)
            .where(Attendance.learner_id == learner.id, not_cancelled)
            .order_by(LearningSession.starts_at.desc())
            .limit(ATTENDANCE_SHOWN)
        ).all()
        counts = dict(db.execute(
            select(Attendance.status, func.count(Attendance.id))
            .join(LearningSession, Attendance.session_id == LearningSession.id)
            .where(Attendance.learner_id == learner.id, not_cancelled)
            .group_by(Attendance.status)
        ).all())
        attended = counts.get("present", 0) + counts.get("late", 0)
        marked = attended + counts.get("absent", 0)

    return templates.TemplateResponse(request, "family_child.html", {
        "family": member,
        "org": org,
        "link": link,
        "learner": learner,
        "children": children,
        "upcoming": upcoming_sessions(db, learner),
        "upcoming_days": UPCOMING_DAYS,
        "progress": progress,
        "completed": completed,
        "attendance": attendance,
        "attended": attended,
        "marked": marked,
        "rate": round(attended / marked * 100) if marked else None,
        "mark_labels": MARK_LABELS,
        "shown_limit": ATTENDANCE_SHOWN,
        "message": request.session.pop("flash", None),
    })


# ---------- Family account ----------

def account_page(request, member, details=None, errors=None, status_code=200):
    return templates.TemplateResponse(request, "family_account.html", {
        "family": member,
        "values": details or {"full_name": member.full_name},
        "errors": errors or [],
        "message": request.session.pop("flash", None),
    }, status_code=status_code)


@router.get("/account")
def family_account(request: Request, db: Session = Depends(get_db)):
    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    return account_page(request, member)


@router.post("/account/details")
def family_account_details(request: Request, full_name: str = Form(""), notify_progress: str = Form(""),
                           csrf_token: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf_token)
    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    name = full_name.strip()
    if not 1 <= len(name) <= 200:
        return account_page(request, member, {"full_name": name},
                            [("full_name", "Your full name: enter between 1 and 200 characters.")],
                            status_code=status.HTTP_400_BAD_REQUEST)
    if name != member.full_name:
        log_family(db, member, "family.renamed", f"{member.full_name} changed their name to {name}")
        member.full_name = name
    member.notify_progress = bool(notify_progress)
    db.commit()
    request.session["flash"] = "Your details have been saved."
    return redirect("/family/account")


@router.post("/account/password")
def family_account_password(request: Request, current_password: str = Form(""), password: str = Form(""),
                            confirm_password: str = Form(""), csrf_token: str = Form(""),
                            db: Session = Depends(get_db)):
    check_csrf(request, csrf_token)
    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    errors = []
    if not verify_password(current_password, member.hashed_password):
        errors.append(("current_password", "Current password: this isn't your current password."))
    errors += password_errors(password, confirm_password)
    if errors:
        return account_page(request, member, errors=errors, status_code=status.HTTP_400_BAD_REQUEST)

    member.hashed_password = hash_password(password)
    db.commit()
    start_family_session(request, member)  # keeps this device signed in; others are signed out
    request.session["flash"] = "Your password has been changed. Other devices have been signed out."
    return redirect("/family/account")


# ---------- Certificate download ----------

@router.get("/certificates/{certificate_id}/pdf")
def family_certificate_pdf(request: Request, certificate_id: int, db: Session = Depends(get_db)):
    from fastapi.responses import Response

    from app.certificates import build_certificate_pdf

    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    cert = db.get(Certificate, certificate_id)
    # Their own child's valid certificate only, and only if the organisation shares certificates
    child_ids = {child.id for _, child in children_of(db, member)}
    if (
        cert is None
        or not cert.is_valid
        or cert.learner_id not in child_ids
        or not member.organisation.family_show_certificates
    ):
        return message_page(request, "Page not found", [
            "You can only download certificates for children connected to your account.",
        ], link=("/family", "Back to the family area"), status_code=404, family=member)
    return Response(content=build_certificate_pdf(cert), media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="certificate-{cert.code}.pdf"',
        "Cache-Control": "private, no-store",
    })


# ---------- Add a session to a calendar ----------

@router.get("/sessions/{session_id}.ics")
def family_session_calendar(request: Request, session_id: int, db: Session = Depends(get_db)):
    from fastapi.responses import Response

    member = current_family_member(request, db)
    if member is None:
        return redirect("/family/login")
    # Only a session one of their children is expected at
    for _, child in children_of(db, member):
        for s in upcoming_sessions(db, child, limit=50):
            if s.id == session_id and not s.is_cancelled:
                return Response(content=session_ics(s, family_name(child)), media_type="text/calendar", headers={
                    "Content-Disposition": f'attachment; filename="session-{s.id}.ics"',
                    "Cache-Control": "private, no-store",
                })
    return message_page(request, "Page not found", [
        "This session isn't coming up for any child connected to your account, or it has been cancelled.",
    ], link=("/family", "Back to the family area"), status_code=404, family=member)
