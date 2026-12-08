from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.activity import log_activity
from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_editor
from app.models import Enrolment, Learner, Milestone, MilestoneProgress, Track, User
from app.routers.tracks import get_org_track
from app.schemas import (
    EnrolmentCreate,
    EnrolmentOut,
    LearnerCreate,
    LearnerOut,
    LearnerUpdate,
    MilestoneStatus,
    ProgressCreate,
    ProgressOut,
    TrackProgress,
)

router = APIRouter(prefix="/learners", tags=["learners"])


def get_org_learner(db: Session, learner_id: int, organisation_id: int) -> Learner:
    learner = db.scalar(
        select(Learner).where(
            Learner.id == learner_id,
            Learner.organisation_id == organisation_id,
        )
    )
    if learner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Learner not found"
        )
    return learner


def get_org_milestone(db: Session, milestone_id: int, organisation_id: int) -> Milestone:
    milestone = db.scalar(
        select(Milestone)
        .join(Track)
        .where(
            Milestone.id == milestone_id,
            Track.organisation_id == organisation_id,
        )
    )
    if milestone is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found"
        )
    return milestone


# ---------- Learners: everyone can view, staff and admins can add ----------

@router.get("", response_model=list[LearnerOut])
def list_learners(
    include_archived: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = select(Learner).where(Learner.organisation_id == user.organisation_id)
    if not include_archived:
        query = query.where(Learner.is_active.is_(True))
    return db.scalars(query.order_by(Learner.display_name)).all()


@router.post("", response_model=LearnerOut, status_code=status.HTTP_201_CREATED)
def create_learner(
    data: LearnerCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = Learner(
        organisation_id=user.organisation_id,
        **data.model_dump(exclude={"name_preference"}),
        name_preference=data.name_preference or user.organisation.learner_name_default,
    )
    learner.refresh_display_name()
    db.add(learner)
    db.flush()
    log_activity(db, user, "learner.created", f"Added learner {learner.display_name}", learner=learner)
    db.commit()
    db.refresh(learner)
    return learner


@router.get("/{learner_id}", response_model=LearnerOut)
def get_learner(
    learner_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_org_learner(db, learner_id, user.organisation_id)


# ---------- Learners: only admins can edit or remove ----------

@router.patch("/{learner_id}", response_model=LearnerOut)
def update_learner(
    learner_id: int,
    data: LearnerUpdate,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    changed = []
    for field, value in data.model_dump(exclude_unset=True).items():
        if field in ("name_preference", "is_active") and value is None:
            continue  # these columns must always have a value
        if getattr(learner, field) != value:
            changed.append(field.replace("_", " "))
            setattr(learner, field, value)

    if not learner.has_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A learner needs a first name or a nickname",
        )
    if learner.last_name and not learner.first_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add a first name to go with the last name",
        )

    learner.refresh_display_name()
    if changed:
        log_activity(db, user, "learner.edited",
                     f"Updated {', '.join(changed)} for {learner.display_name}", learner=learner)
    db.commit()
    db.refresh(learner)
    return learner


@router.delete("/{learner_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_learner(
    learner_id: int,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Archive rather than delete, so attendance and progress history stay in reports."""
    learner = get_org_learner(db, learner_id, user.organisation_id)
    if learner.is_active:
        learner.is_active = False
        log_activity(db, user, "learner.archived", f"Archived learner {learner.display_name}", learner=learner)
        db.commit()


# ---------- Enrolments ----------

@router.get("/{learner_id}/enrolments", response_model=list[EnrolmentOut])
def list_enrolments(
    learner_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    return learner.enrolments


@router.post(
    "/{learner_id}/enrolments",
    response_model=EnrolmentOut,
    status_code=status.HTTP_201_CREATED,
)
def enrol_learner(
    learner_id: int,
    data: EnrolmentCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    track = get_org_track(db, data.track_id, user.organisation_id)

    existing = db.scalar(
        select(Enrolment.id).where(
            Enrolment.learner_id == learner.id,
            Enrolment.track_id == track.id,
        )
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Learner is already enrolled on this course",
        )

    enrolment = Enrolment(learner_id=learner.id, track_id=track.id)
    db.add(enrolment)
    log_activity(db, user, "enrolment.created",
                 f"Enrolled {learner.display_name} on {track.name}", learner=learner, track=track)
    db.commit()
    db.refresh(enrolment)
    return enrolment


# ---------- Progress ----------

@router.get("/{learner_id}/progress", response_model=list[TrackProgress])
def learner_progress(
    learner_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)

    done = {
        p.milestone_id: p.completed_at
        for p in db.scalars(
            select(MilestoneProgress).where(MilestoneProgress.learner_id == learner.id)
        )
    }

    result = []
    for enrolment in learner.enrolments:
        track = enrolment.track
        milestones = [
            MilestoneStatus(
                id=m.id,
                title=m.title,
                position=m.position,
                completed=m.id in done,
                completed_at=done.get(m.id),
            )
            for m in track.milestones
            if m.is_active  # retired milestones don't count towards progress
        ]
        completed = sum(1 for m in milestones if m.completed)
        total = len(milestones)
        result.append(
            TrackProgress(
                track_id=track.id,
                track_name=track.name,
                completed=completed,
                total=total,
                percent=round(completed / total * 100) if total else 0,
                milestones=milestones,
            )
        )
    return result


@router.post(
    "/{learner_id}/progress",
    response_model=ProgressOut,
    status_code=status.HTTP_201_CREATED,
)
def record_progress(
    learner_id: int,
    data: ProgressCreate,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    milestone = get_org_milestone(db, data.milestone_id, user.organisation_id)

    if not milestone.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This milestone has been retired",
        )

    enrolled = db.scalar(
        select(Enrolment.id).where(
            Enrolment.learner_id == learner.id,
            Enrolment.track_id == milestone.track_id,
        )
    )
    if not enrolled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Learner is not enrolled on this milestone's course",
        )

    existing = db.scalar(
        select(MilestoneProgress.id).where(
            MilestoneProgress.learner_id == learner.id,
            MilestoneProgress.milestone_id == milestone.id,
        )
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This milestone is already recorded for this learner",
        )

    progress = MilestoneProgress(
        learner_id=learner.id,
        milestone_id=milestone.id,
        recorded_by_id=user.id,
    )
    db.add(progress)
    log_activity(db, user, "milestone.achieved",
                 f"{learner.display_name} achieved '{milestone.title}'",
                 learner=learner, track=milestone.track)
    db.commit()
    db.refresh(progress)
    return progress


@router.delete(
    "/{learner_id}/progress/{milestone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_progress(
    learner_id: int,
    milestone_id: int,
    user: User = Depends(require_editor),
    db: Session = Depends(get_db),
):
    learner = get_org_learner(db, learner_id, user.organisation_id)
    progress = db.scalar(
        select(MilestoneProgress).where(
            MilestoneProgress.learner_id == learner.id,
            MilestoneProgress.milestone_id == milestone_id,
        )
    )
    if progress is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Progress not found"
        )
    milestone = progress.milestone
    log_activity(db, user, "milestone.removed",
                 f"Removed '{milestone.title}' from {learner.display_name}'s progress",
                 learner=learner, track=milestone.track)
    db.delete(progress)
    db.commit()