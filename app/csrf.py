import secrets

from fastapi import HTTPException, Request, status


def csrf_token(request: Request) -> str:
    """Return this visitor's form token, creating one if needed."""
    token = request.session.get("csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def check_csrf(request: Request, submitted: str) -> None:
    """Reject the form unless it carries the token from this visitor's session."""
    expected = request.session.get("csrf_token")
    if not expected or not secrets.compare_digest(expected, submitted):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This form has expired. Go back, refresh the page and try again.",
        )