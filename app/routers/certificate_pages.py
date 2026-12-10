"""Issuing, downloading and revoking certificates, and the public page that verifies them."""
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.certificates import (
    build_certificate_pdf,
    can_issue,
    certificate_name,
    new_code,
    normalise_code,
)
from app.csrf import check_csrf
from app.family_notify import send_certificate_email
from app.database import get_db
from app.dependencies import get_optional_user
from app.models import Certificate, Enrolment, Learner, User
from app.routers.learner_pages import (
    flash,
    flash_error,
    get_enrolment,
    get_learner,
    not_found,
    pop_error,
    pop_flash,
    utc_now,
)
from app.routers.pages import forbidden, redirect
from app.templating import templates, words

router = APIRouter(include_in_schema=False)

MAX_REASON = 500


# ---------- Helpers ----------

def valid_certificate(db: Session, enrolment: Enrolment) -> Certificate | None:
    return db.scalar(
        select(Certificate).where(Certificate.enrolment_id == enrolment.id, Certificate.revoked_at.is_(None))
    )


def get_certificate(db: Session, user: User, certificate_id: int) -> Certificate | None:
    """A certificate from this organisation only."""
    return db.scalar(
        select(Certificate).where(
            Certificate.id == certificate_id, Certificate.organisation_id == user.organisation_id
        )
    )


def issue_problem(request, db, user, learner, enrolment):
    """Redirect with an explanation if a certificate can't be issued, otherwise None."""
    back = f"/app/learners/{learner.id}#course-{enrolment.track_id}"
    W = words(user.organisation)
    if enrolment.status != "completed":
        flash_error(request, f"Certificates can only be issued for completed {W['courses']}.")
    elif not can_issue(user, enrolment.track):
        flash_error(request, f"Only an admin or the {W['course']} lead can issue certificates for "
                             f"{enrolment.track.name}.")
    elif valid_certificate(db, enrolment):
        flash_error(request, "A certificate has already been issued for this. Revoke it first to issue a new one.")
    elif not certificate_name(learner):
        flash_error(request, "This learner has no name recorded. Add their name before issuing a certificate.")
    else:
        return None
    return redirect(back)


# ---------- Issue (admins and the course lead) ----------

@router.get("/app/learners/{learner_id}/enrolments/{enrolment_id}/certificate")
def certificate_issue_confirm(request: Request, learner_id: int, enrolment_id: int,
                              user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None:
        return not_found(request, user)
    if (problem := issue_problem(request, db, user, learner, enrolment)) is not None:
        return problem

    return templates.TemplateResponse(request, "certificate_issue.html", {
        "user": user,
        "learner": learner,
        "enrolment": enrolment,
        "printed_name": certificate_name(learner),
        "milestone_count": sum(1 for m in enrolment.track.milestones if m.is_active),
        "completed_at": enrolment.ended_at,
    })


@router.post("/app/learners/{learner_id}/enrolments/{enrolment_id}/certificate")
def certificate_issue(request: Request, learner_id: int, enrolment_id: int, background_tasks: BackgroundTasks,
                      csrf_token: str = Form(""),
                      user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    check_csrf(request, csrf_token)
    learner = get_learner(db, learner_id, user.organisation_id)
    enrolment = get_enrolment(db, learner, enrolment_id) if learner else None
    if enrolment is None:
        return not_found(request, user)
    if (problem := issue_problem(request, db, user, learner, enrolment)) is not None:
        return problem

    # Codes are random; on the rare chance of a clash, the database rejects it and we try again
    for _ in range(5):
        cert = Certificate(
            organisation_id=user.organisation_id,
            learner_id=learner.id,
            enrolment_id=enrolment.id,
            track_id=enrolment.track_id,
            code=new_code(),
            learner_name=certificate_name(learner),
            course_name=enrolment.track.name,
            milestone_count=sum(1 for m in enrolment.track.milestones if m.is_active),
            completed_at=enrolment.ended_at or utc_now(),
            signer_name=user.full_name,
            signer_title=user.job_title,
            issued_by_id=user.id,
        )
        db.add(cert)
        log_activity(db, user, "certificate.issued",
                     f"Issued certificate {cert.code} for {enrolment.track.name}",
                     learner=learner, track=enrolment.track)
        try:
            db.commit()
            break
        except IntegrityError:
            db.rollback()
            if valid_certificate(db, enrolment):  # someone else issued one at the same moment
                flash_error(request, "A certificate was issued for this a moment ago.")
                return redirect(f"/app/learners/{learner.id}#course-{enrolment.track_id}")
    else:
        flash_error(request, "The certificate couldn't be issued. Please try again.")
        return redirect(f"/app/learners/{learner.id}#course-{enrolment.track_id}")

    background_tasks.add_task(send_certificate_email, cert.id)  # tells families, if they get progress emails
    flash(request, f"Certificate {cert.code} issued and signed by you.")
    return redirect(f"/app/learners/{learner.id}#course-{enrolment.track_id}")


# ---------- Certificate register (all staff) ----------

@router.get("/app/certificates")
def certificate_list(request: Request, show: str = "valid",
                     user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    if show not in ("valid", "revoked", "all"):
        show = "valid"
    query = select(Certificate).where(Certificate.organisation_id == user.organisation_id)
    if show == "valid":
        query = query.where(Certificate.revoked_at.is_(None))
    elif show == "revoked":
        query = query.where(Certificate.revoked_at.is_not(None))
    certificates = db.scalars(query.order_by(Certificate.issued_at.desc())).all()
    return templates.TemplateResponse(request, "certificates.html", {
        "user": user,
        "certificates": certificates,
        "show": show,
        "message": pop_flash(request),
        "error": pop_error(request),
    })


@router.get("/app/certificates/{certificate_id}/pdf")
def certificate_pdf(request: Request, certificate_id: int,
                    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    cert = get_certificate(db, user, certificate_id)
    if cert is None:
        return not_found(request, user)
    pdf = build_certificate_pdf(cert)
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="certificate-{cert.code}.pdf"',
        "Cache-Control": "private, no-store",
    })


# ---------- Revoke (admins only) ----------

def revoke_form(request, user, cert, values=None, errors=None, status_code=200):
    return templates.TemplateResponse(request, "certificate_revoke.html", {
        "user": user, "cert": cert, "values": values or {}, "errors": errors or [], "max_reason": MAX_REASON,
    }, status_code=status_code)


@router.get("/app/certificates/{certificate_id}/revoke")
def certificate_revoke_confirm(request: Request, certificate_id: int,
                               user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    cert = get_certificate(db, user, certificate_id)
    if cert is None or not cert.is_valid:
        return not_found(request, user)
    return revoke_form(request, user, cert)


@router.post("/app/certificates/{certificate_id}/revoke")
def certificate_revoke(request: Request, certificate_id: int, reason: str = Form(""), csrf_token: str = Form(""),
                       user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return redirect("/login")
    if user.role != "admin":
        return forbidden(request, user)
    check_csrf(request, csrf_token)
    cert = get_certificate(db, user, certificate_id)
    if cert is None or not cert.is_valid:
        return not_found(request, user)

    reason = reason.strip()
    if not reason:
        return revoke_form(request, user, cert, {"reason": reason},
                           [("reason", "Reason: say why the certificate is being revoked.")],
                           status_code=status.HTTP_400_BAD_REQUEST)
    if len(reason) > MAX_REASON:
        return revoke_form(request, user, cert, {"reason": reason},
                           [("reason", f"Reason: use {MAX_REASON} characters or fewer.")],
                           status_code=status.HTTP_400_BAD_REQUEST)

    cert.revoked_at = utc_now()
    cert.revoked_by_id = user.id
    cert.revoke_reason = reason
    log_activity(db, user, "certificate.revoked", f"Revoked certificate {cert.code}. Reason: {reason}",
                 learner=cert.learner, track=cert.track)
    db.commit()
    flash(request, f"Certificate {cert.code} has been revoked. The verify page now shows it as revoked.")
    return redirect(f"/app/learners/{cert.learner_id}#course-{cert.track_id}")


# ---------- Public verification (no sign-in) ----------

@router.get("/verify")
def verify_form(request: Request, code: str = ""):
    if code:
        clean = normalise_code(code)
        if clean:
            return redirect(f"/verify/{clean}")
        return templates.TemplateResponse(request, "verify.html", {
            "user": None, "searched": code, "cert": None,
            "error": "That doesn't look like a certificate code. Codes look like IT-7K3M-Q9XA.",
        }, status_code=status.HTTP_400_BAD_REQUEST)
    return templates.TemplateResponse(request, "verify.html", {"user": None, "searched": None, "cert": None})


@router.get("/verify/{code}")
def verify_code(request: Request, code: str, db: Session = Depends(get_db)):
    clean = normalise_code(code)
    cert = db.scalar(select(Certificate).where(Certificate.code == clean)) if clean else None
    return templates.TemplateResponse(request, "verify.html", {
        "user": None, "searched": code, "cert": cert,
    }, status_code=200 if cert else 404)
