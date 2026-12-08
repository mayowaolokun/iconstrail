from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import session_fingerprint


def _session_user(request: Request, db: Session) -> User | None:
    """The signed-in user, if their session is still valid. Otherwise clears it."""
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or request.session.get("pw") != session_fingerprint(user.hashed_password)
    ):
        request.session.clear()
        return None
    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """For the JSON API: 401 if not signed in."""
    user = _session_user(request, db)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not logged in")
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """For web pages: None if not signed in, so the page can redirect to sign in."""
    return _session_user(request, db)


def require_editor(user: User = Depends(get_current_user)) -> User:
    if user.role not in ("admin", "facilitator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to do this",
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an admin can do this",
        )
    return user