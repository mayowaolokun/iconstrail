"""Staff side of the family area: admins invite parents and carers to see one learner, and end access."""
from datetime import datetime, timezone

import csv
import io

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, status
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.config import settings
from app.csrf import check_csrf
from app.database import get_db
from app.dependencies import get_optional_user
from app.family import (
    MAX_FAMILY_PER_LEARNER,
    RELATIONSHIPS,
    FamilyInviteForm,
    family_invite_expiry,
    family_name,
)
from app.invites import hash_token, new_token
from app.mailer import send_email
from app.models import FamilyInvite, FamilyLink, FamilyMember, Learner, User
from app.routers.learner_pages import (
    admin_only,
    flash,
    flash_error,
    get_learner,
    not_found,
    pop_error,
    pop_flash,
    utc_now,
)
from app.routers.pages import redirect
from app.templating import templates

router = APIRouter(prefix="/app/learners/{learner_id}/family", include_in_schema=False)
# The whole organisation's family accounts and consent records
families_router = APIRouter(prefix="/app/families", include_in_schema=False)

FIELD_LABELS = {"email": "Email address", "relationship_type": "Relationship"}


# ---------- Helpers ----------

def pending_invites(db: Session, learner: Learner) -> list[FamilyInvite]:
    return db.scalars(
        select(FamilyInvite)
        .where(
            FamilyInvite.learner_id == learner.id,
            FamilyInvite.accepted_at.is_(None),
            FamilyInvite.expires_at > datetime.now(timezone.utc),
        )
        .order_by(FamilyInvite.created_at.desc())
    ).all()


def learner_links(db: Session, learner: Learner) -> list[FamilyLink]:
    """Current links first, then ended ones, which stay as a record."""
    return db.scalars(
        select(FamilyLink)
        .where(FamilyLink.learner_id == learner.id)
        .order_by(FamilyLink.is_active.desc(), FamilyLink.created_at)
    ).all()


def get_link(db: Session, learner: Learner, link_id: int) -> FamilyLink | None:
    """A link for this learner only (the learner has already been checked against the organisation)."""
    return db.scalar(
        select(FamilyLink).where(FamilyLink.id == link_id, FamilyLink.learner_id == learner.id)
    )


def family_page(request, db, user, learner, values=None, errors=None, invite_link=None, status_code=200):
    return templates.TemplateResponse(request, "learner_family.html", {
        "user": user,
        "learner": learner,
        "links": learner_links(db, learner),
        "pending": pending_invites(db, learner),
        "relationships": RELATIONSHIPS,
        "values": values or {"relationship_type": "parent"},
        "errors": errors or [],
        "invite_link": invite_link,
        "message": pop_flash(request),
        "error": pop_error(request),
    }, status_code=status_code)


# ---------- Family page for one learner (admin only) ----------

@router.get("")
def learner_family(request: Request, learner_id: int,
                   user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)
    return family_page(request, db, user, learner)


@router.post("/invite")
def family_invite(
    request: Request,
    learner_id: int,
    background_tasks: BackgroundTasks,
    email: str = Form(""),
    relationship_type: str = Form("parent"),
    csrf_token: str = Form(""),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    if learner is None:
        return not_found(request, user)
    back = f"/app/learners/{learner.id}/family"

    if not user.organisation.family_access:
        flash_error(request, "Family access is turned off. Turn it on in Settings first.")
        return redirect(back)
    if not learner.is_active:
        flash_error(request, "Restore this learner before inviting their family.")
        return redirect(back)

    values = {"email": email.strip(), "relationship_type": relationship_type}
    errors: list[tuple[str, str]] = []
    data = None
    try:
        data = FamilyInviteForm(email=values["email"], relationship_type=relationship_type)
    except ValidationError as exc:
        for err in exc.errors():
            field = str(err["loc"][0]) if err["loc"] else "email"
            if field == "relationship_type":
                message = "choose one of the options."
            else:
                message = "enter an email address like name@example.com."
            errors.append((field, f"{FIELD_LABELS.get(field, 'This field')}: {message}"))

    if data:
        email_lower = data.email.lower()
        already_linked = db.scalar(
            select(FamilyLink.id)
            .join(FamilyMember, FamilyLink.family_member_id == FamilyMember.id)
            .where(
                FamilyLink.learner_id == learner.id,
                FamilyLink.is_active.is_(True),
                FamilyMember.organisation_id == user.organisation_id,
                FamilyMember.email == email_lower,
            )
        )
        closed = db.scalar(
            select(FamilyMember.id).where(
                FamilyMember.organisation_id == user.organisation_id,
                FamilyMember.email == email_lower,
                FamilyMember.is_active.is_(False),
            )
        )
        if closed:
            errors.append(("email", "Email address: this family account is closed. Reopen it on the "
                                    "Families page first."))
        elif already_linked:
            errors.append(("email", f"Email address: this person already has family access for "
                                    f"{learner.display_name}."))
        else:
            active_count = db.scalar(
                select(func.count(FamilyLink.id))
                .where(FamilyLink.learner_id == learner.id, FamilyLink.is_active.is_(True))
            )
            # A new invite to the same email replaces the old one, so it doesn't count twice
            waiting = [i for i in pending_invites(db, learner) if i.email != email_lower]
            if active_count + len(waiting) >= MAX_FAMILY_PER_LEARNER:
                errors.append(("email", f"Email address: a learner can have up to {MAX_FAMILY_PER_LEARNER} "
                                        "family members connected or invited. End one first."))

    if errors:
        return family_page(request, db, user, learner, values, errors, status_code=status.HTTP_400_BAD_REQUEST)

    # Replace any earlier unused invite for this person and learner, so only the newest link works
    db.execute(
        delete(FamilyInvite).where(
            FamilyInvite.learner_id == learner.id,
            FamilyInvite.email == email_lower,
            FamilyInvite.accepted_at.is_(None),
        )
    )
    token = new_token()
    db.add(FamilyInvite(
        organisation_id=user.organisation_id,
        learner_id=learner.id,
        email=email_lower,
        relationship_type=data.relationship_type,
        token_hash=hash_token(token),
        invited_by_id=user.id,
        expires_at=family_invite_expiry(),
    ))
    relation = RELATIONSHIPS[data.relationship_type].lower()
    log_activity(db, user, "family.invited",
                 f"Invited {email_lower} ({relation}) to the family area", learner=learner)
    db.commit()

    link = f"{settings.base_url.rstrip('/')}/family/invite/{token}"
    org = user.organisation
    child = family_name(learner)
    background_tasks.add_task(
        send_email,
        email_lower,
        f"See {child}'s progress at {org.name}",
        f"Hello,\n\n"
        f"{org.name} uses IconsTrail to record attendance and progress. "
        f"{user.full_name} has invited you to the family area, where you can see "
        f"{child}'s information.\n\n"
        f"Use this link to set up your access. It works once and expires in 14 days:\n\n"
        f"{link}\n\n"
        f"If you weren't expecting this email, you can ignore it"
        f"{f' or contact {org.contact_email}' if org.contact_email else ''}.\n\n"
        f"{org.name}",
    )
    # Shown on screen as well, in case the email lands in spam or the family prefers a message
    return family_page(request, db, user, learner, invite_link=link)


@router.post("/invites/{invite_id}/revoke")
def family_invite_revoke(request: Request, learner_id: int, invite_id: int, csrf_token: str = Form(""),
                         user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    invite = db.scalar(
        select(FamilyInvite).where(
            FamilyInvite.id == invite_id,
            FamilyInvite.learner_id == learner.id,
            FamilyInvite.accepted_at.is_(None),
        )
    ) if learner else None
    if invite is None:
        return not_found(request, user)

    log_activity(db, user, "family.invite_revoked",
                 f"Cancelled the family invite for {invite.email}", learner=learner)
    db.delete(invite)
    db.commit()
    flash(request, f"The invite for {invite.email} has been cancelled. The link no longer works.")
    return redirect(f"/app/learners/{learner.id}/family")


# ---------- End a family member's access to this learner (admin only) ----------

@router.get("/links/{link_id}/end")
def family_link_end_confirm(request: Request, learner_id: int, link_id: int,
                            user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    learner = get_learner(db, learner_id, user.organisation_id)
    link = get_link(db, learner, link_id) if learner else None
    if link is None or not link.is_active:
        return not_found(request, user)

    person = link.family_member
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"End {person.full_name}'s access to {learner.display_name}?",
        "points": [
            f"{person.full_name} will no longer see {learner.display_name}'s information.",
            "Their consent record is kept, together with the date access ended.",
            "If they're connected to other learners, that access isn't affected.",
            "To give access again later, send a new invite.",
        ],
        "action": f"/app/learners/{learner.id}/family/links/{link.id}/end",
        "button": "End access",
        "cancel": f"/app/learners/{learner.id}/family",
        "danger": True,
    })


@router.post("/links/{link_id}/end")
def family_link_end(request: Request, learner_id: int, link_id: int, csrf_token: str = Form(""),
                    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    link = get_link(db, learner, link_id) if learner else None
    if link is None or not link.is_active:
        return not_found(request, user)

    link.is_active = False
    link.ended_at = utc_now()
    link.ended_by_id = user.id
    person = link.family_member
    log_activity(db, user, "family.ended",
                 f"Ended family access for {person.full_name} "
                 f"({RELATIONSHIPS.get(link.relationship_type, link.relationship_type).lower()})",
                 learner=learner)
    db.commit()
    flash(request, f"{person.full_name} no longer has access to {learner.display_name}.")
    return redirect(f"/app/learners/{learner.id}/family")


# ---------- All family accounts and consent records (admin only) ----------

@families_router.get("")
def families_list(request: Request, user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    members = db.scalars(
        select(FamilyMember)
        .where(FamilyMember.organisation_id == user.organisation_id)
        .order_by(FamilyMember.is_active.desc(), FamilyMember.full_name)
    ).all()
    waiting = db.scalar(
        select(func.count(FamilyInvite.id)).where(
            FamilyInvite.organisation_id == user.organisation_id,
            FamilyInvite.accepted_at.is_(None),
            FamilyInvite.expires_at > datetime.now(timezone.utc),
        )
    )
    connected_learners = len({
        link.learner_id for m in members if m.is_active for link in m.links if link.is_active
    })
    return templates.TemplateResponse(request, "families.html", {
        "user": user,
        "members": members,
        "waiting": waiting,
        "connected_learners": connected_learners,
        "message": pop_flash(request),
        "error": pop_error(request),
    })


def csv_safe(value) -> str:
    """Stop spreadsheet apps treating a cell as a formula (CSV injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@families_router.get("/consent.csv")
def families_consent_csv(user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return redirect("/app")
    from app.templating import uk_date  # same date format as the pages

    rows = db.execute(
        select(FamilyLink, FamilyMember, Learner)
        .join(FamilyMember, FamilyLink.family_member_id == FamilyMember.id)
        .join(Learner, FamilyLink.learner_id == Learner.id)
        .where(FamilyMember.organisation_id == user.organisation_id)
        .order_by(Learner.display_name, FamilyMember.full_name)
    ).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Learner", "Family member", "Email", "Relationship", "Consent given", "Signed as",
                     "Consent wording", "Access", "Access ended", "Account"])
    for link, member, learner in rows:
        writer.writerow([csv_safe(v) for v in (
            learner.display_name, member.full_name, member.email,
            RELATIONSHIPS.get(link.relationship_type, link.relationship_type),
            uk_date(link.consent_at), link.consent_name, link.consent_version,
            "Current" if link.is_active else "Ended", uk_date(link.ended_at),
            "Open" if member.is_active else "Closed",
        )])
    filename = f"iconstrail-family-consent-{datetime.now(timezone.utc):%Y-%m-%d}.csv"
    # The BOM helps Excel open the file as UTF-8, so names with accents display correctly
    return Response(content="\ufeff" + buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def get_member(db: Session, user: User, member_id: int) -> FamilyMember | None:
    return db.scalar(
        select(FamilyMember).where(FamilyMember.id == member_id, FamilyMember.organisation_id == user.organisation_id)
    )


@families_router.get("/{member_id}/close")
def family_close_confirm(request: Request, member_id: int,
                         user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    member = get_member(db, user, member_id)
    if member is None or not member.is_active:
        return not_found(request, user)
    current = [link for link in member.links if link.is_active]
    return templates.TemplateResponse(request, "confirm.html", {
        "user": user,
        "heading": f"Close {member.full_name}'s family account?",
        "points": [
            f"They'll be signed out straight away and won't be able to sign in.",
            (f"Their access to {len(current)} learner{'' if len(current) == 1 else 's'} will end."
             if current else "They aren't connected to any learners at the moment."),
            "Consent records are kept, together with the date access ended.",
            "You can reopen the account later; each child then needs a new invite.",
        ],
        "action": f"/app/families/{member.id}/close",
        "button": "Close account",
        "cancel": "/app/families",
        "danger": True,
    })


@families_router.post("/{member_id}/close")
def family_close(request: Request, member_id: int, csrf_token: str = Form(""),
                 user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    member = get_member(db, user, member_id)
    if member is None or not member.is_active:
        return not_found(request, user)

    now = utc_now()
    member.is_active = False
    for link in member.links:
        if link.is_active:
            link.is_active = False
            link.ended_at = now
            link.ended_by_id = user.id
            log_activity(db, user, "family.ended",
                         f"Ended family access for {member.full_name} (account closed)", learner=link.learner)
    # Unused invites to this email would otherwise point at a closed account
    db.execute(delete(FamilyInvite).where(
        FamilyInvite.organisation_id == user.organisation_id,
        FamilyInvite.email == member.email,
        FamilyInvite.accepted_at.is_(None),
    ))
    log_activity(db, user, "family.closed", f"Closed the family account for {member.full_name} ({member.email})")
    db.commit()
    flash(request, f"{member.full_name}'s family account has been closed.")
    return redirect("/app/families")


@families_router.post("/{member_id}/reopen")
def family_reopen(request: Request, member_id: int, csrf_token: str = Form(""),
                  user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (blocked := admin_only(request, user)) is not None:
        return blocked
    check_csrf(request, csrf_token)
    member = get_member(db, user, member_id)
    if member is None or member.is_active:
        return not_found(request, user)
    member.is_active = True
    log_activity(db, user, "family.reopened", f"Reopened the family account for {member.full_name} ({member.email})")
    db.commit()
    flash(request, f"{member.full_name}'s account is open again. Invite them from each learner's Family access page.")
    return redirect("/app/families")
