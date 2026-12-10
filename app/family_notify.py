"""Progress emails to families.

Milestone emails are gathered: when staff tick several milestones in a row, families get one
email a few minutes after the last tick, listing everything achieved that day, not one per tick.
Completion emails are sent straight away.
"""
import asyncio
import logging
import os
from datetime import datetime, time, timezone

from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import SessionLocal
from app.family import family_name
from app.mailer import send_email
from app.models import Enrolment, FamilyLink, FamilyMember, Learner, Milestone, MilestoneProgress
from app.templating import UK, words

logger = logging.getLogger("iconstrail.family")

# Wait this long after the last tick before emailing. Set FAMILY_NOTIFY_DELAY=10 in .env to test quickly.
NOTIFY_DELAY_SECONDS = int(os.getenv("FAMILY_NOTIFY_DELAY", "600"))


def recipients(db, learner: Learner) -> list[FamilyMember]:
    """Family members who can see this learner and want progress emails."""
    return db.scalars(
        select(FamilyMember)
        .join(FamilyLink, FamilyLink.family_member_id == FamilyMember.id)
        .where(
            FamilyLink.learner_id == learner.id,
            FamilyLink.is_active.is_(True),
            FamilyMember.is_active.is_(True),
            FamilyMember.notify_progress.is_(True),
            FamilyMember.organisation_id == learner.organisation_id,
        )
    ).all()


def child_link(learner: Learner) -> str:
    return f"{settings.base_url.rstrip('/')}/family/children/{learner.id}"


def footer(org) -> str:
    return (f"You're getting this because you're connected to the {org.name} family area. "
            f"You can turn these emails off on your account page.\n\n{org.name}")


# ---------- Milestones (gathered) ----------

async def milestone_digest(learner_id: int, progress_id: int, delay: int | None = None) -> None:
    """Run as a background task after a milestone is ticked."""
    await asyncio.sleep(NOTIFY_DELAY_SECONDS if delay is None else delay)
    try:
        await run_in_threadpool(send_milestone_digest, learner_id, progress_id)
    except Exception:  # an email problem must never affect anything else
        logger.exception("Could not send the milestone email for learner %s", learner_id)


def send_milestone_digest(learner_id: int, progress_id: int) -> None:
    with SessionLocal() as db:
        learner = db.get(Learner, learner_id)
        if learner is None or not learner.is_active:
            return
        org = learner.organisation
        if not (org.family_access and org.family_show_progress):
            return

        # Only the newest tick sends. If a later milestone was ticked, its task sends instead;
        # if this one was unticked, there's nothing new to report.
        latest = db.scalar(select(func.max(MilestoneProgress.id)).where(MilestoneProgress.learner_id == learner.id))
        if latest != progress_id:
            return

        start_of_today = datetime.combine(datetime.now(UK).date(), time.min, tzinfo=UK).astimezone(timezone.utc)
        today = db.execute(
            select(Milestone)
            .join(MilestoneProgress, MilestoneProgress.milestone_id == Milestone.id)
            .where(
                MilestoneProgress.learner_id == learner.id,
                MilestoneProgress.completed_at >= start_of_today,
                Milestone.is_active.is_(True),
            )
            .order_by(MilestoneProgress.completed_at)
        ).scalars().all()
        if not today:
            return

        # Progress so far on each course with a milestone today
        done_ids = set(db.scalars(select(MilestoneProgress.milestone_id).where(MilestoneProgress.learner_id == learner.id)))
        courses = {m.track_id: m.track for m in today}
        progress_lines = []
        for course in courses.values():
            active = [m for m in course.milestones if m.is_active]
            got = sum(1 for m in active if m.id in done_ids)
            progress_lines.append(f"  • {course.name}: {got} of {len(active)} milestones")

        child = family_name(learner)
        achieved_lines = [f"  • {m.title} ({m.track.name})" for m in today]
        plural = "milestone" if len(today) == 1 else "milestones"
        members = recipients(db, learner)
        for member in members:
            send_email(
                member.email,
                f"{child} achieved {len(today)} {plural} today",
                f"Hello {member.full_name},\n\n"
                f"Good news from {org.name}. Today {child} achieved:\n\n"
                + "\n".join(achieved_lines) +
                "\n\nProgress so far:\n\n" + "\n".join(progress_lines) +
                f"\n\nSee more in the family area:\n{child_link(learner)}\n\n" + footer(org),
            )
        if members:
            logger.info("Milestone email for learner %s sent to %s family member(s)", learner.id, len(members))


# ---------- Completions (straight away) ----------

def send_completion_email(learner_id: int, enrolment_id: int) -> None:
    """Run as a background task after a course is marked completed."""
    try:
        with SessionLocal() as db:
            learner = db.get(Learner, learner_id)
            enrolment = db.get(Enrolment, enrolment_id)
            if learner is None or enrolment is None or enrolment.status != "completed":
                return
            org = learner.organisation
            if not (org.family_access and (org.family_show_progress or org.family_show_certificates)):
                return
            child = family_name(learner)
            word = words(org)["course"]
            total = sum(1 for m in enrolment.track.milestones if m.is_active)
            for member in recipients(db, learner):
                send_email(
                    member.email,
                    f"{child} has completed {enrolment.track.name}",
                    f"Hello {member.full_name},\n\n"
                    f"Congratulations! {child} has completed the {enrolment.track.name} {word} at {org.name}, "
                    f"achieving all {total} milestones.\n\n"
                    f"See more in the family area:\n{child_link(learner)}\n\n" + footer(org),
                )
    except Exception:
        logger.exception("Could not send the completion email for learner %s", learner_id)


# ---------- Certificates (straight away) ----------

def send_certificate_email(certificate_id: int) -> None:
    """Run as a background task after a certificate is issued."""
    from app.certificates import verify_url
    from app.models import Certificate

    try:
        with SessionLocal() as db:
            cert = db.get(Certificate, certificate_id)
            if cert is None or not cert.is_valid:
                return
            learner = cert.learner
            org = learner.organisation
            if not (org.family_access and org.family_show_certificates):
                return
            child = family_name(learner)
            for member in recipients(db, learner):
                send_email(
                    member.email,
                    f"{child}'s certificate for {cert.course_name}",
                    f"Hello {member.full_name},\n\n"
                    f"{org.name} has issued {child} a certificate for completing {cert.course_name}, "
                    f"signed by {cert.signer_name}.\n\n"
                    f"Download it from the family area:\n{child_link(learner)}\n\n"
                    f"Anyone can check it's genuine using code {cert.code} at:\n{verify_url(cert.code)}\n\n"
                    + footer(org),
                )
    except Exception:
        logger.exception("Could not send the certificate email for certificate %s", certificate_id)


# ---------- Cancelled sessions (straight away) ----------

def send_cancellation_email(session_id: int) -> None:
    """Tells families when an upcoming session their child is expected at is cancelled.
    Sent to every connected family member, whatever their progress email choice, because it affects travel plans."""
    from app.models import Enrolment, LearningSession

    try:
        with SessionLocal() as db:
            s = db.get(LearningSession, session_id)
            if s is None or not s.is_cancelled:
                return
            starts = s.starts_at if s.starts_at.tzinfo else s.starts_at.replace(tzinfo=timezone.utc)
            if starts <= datetime.now(timezone.utc):  # past sessions: nobody needs telling
                return
            org = s.organisation
            if not org.family_access:
                return
            query = (
                select(FamilyMember, Learner)
                .join(FamilyLink, FamilyLink.family_member_id == FamilyMember.id)
                .join(Learner, FamilyLink.learner_id == Learner.id)
                .where(
                    Learner.organisation_id == org.id,
                    Learner.is_active.is_(True),
                    FamilyLink.is_active.is_(True),
                    FamilyMember.is_active.is_(True),
                )
            )
            if s.track_id is not None:
                query = query.where(Learner.id.in_(
                    select(Enrolment.learner_id).where(Enrolment.track_id == s.track_id, Enrolment.status == "active")
                ))
            # One email per family member, naming all their children affected
            affected: dict[int, tuple[FamilyMember, list[str]]] = {}
            for member, learner in db.execute(query):
                affected.setdefault(member.id, (member, []))[1].append(family_name(learner))

            when = s.starts_at.astimezone(UK).strftime("%A %d %B at %H:%M")
            reason = f"\nReason: {s.cancel_note}\n" if s.cancel_note else ""
            for member, children in affected.values():
                names = " and ".join(sorted(set(children)))
                send_email(
                    member.email,
                    f"Cancelled: {s.title} on {s.starts_at.astimezone(UK):%a %d %b}",
                    f"Hello {member.full_name},\n\n"
                    f"{org.name} has cancelled {s.title} on {when}, which {names} would have attended.\n"
                    f"{reason}\n"
                    f"Please don't travel for this session. Other upcoming sessions are in the family area:\n"
                    f"{settings.base_url.rstrip('/')}/family\n\n{org.name}",
                )
            if affected:
                logger.info("Cancellation email for session %s sent to %s family member(s)", s.id, len(affected))
    except Exception:
        logger.exception("Could not send the cancellation email for session %s", session_id)
