from app.models import ActivityLog, Learner, Track, User


def log_activity(
    db,
    user: User,
    action: str,
    summary: str,
    *,
    learner: Learner | None = None,
    track: Track | None = None,
) -> None:
    """Record a change by a signed-in user. Call before db.commit() so it saves together with the change."""
    db.add(ActivityLog(
        organisation_id=user.organisation_id,
        user_id=user.id,
        learner_id=learner.id if learner else None,
        track_id=track.id if track else None,
        action=action,
        summary=summary[:500],
    ))


def log_system(
    db,
    organisation_id: int,
    action: str,
    summary: str,
    *,
    learner: Learner | None = None,
    track: Track | None = None,
) -> None:
    """Record a change with no signed-in user, such as a learner checking themselves in."""
    db.add(ActivityLog(
        organisation_id=organisation_id,
        user_id=None,
        learner_id=learner.id if learner else None,
        track_id=track.id if track else None,
        action=action,
        summary=summary[:500],
    ))