"""Public pages: privacy notice, terms of use and accessibility statement."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_optional_user
from app.family import current_family_member
from app.legal import ACCESSIBILITY_VERSION, PRIVACY_VERSION, TERMS_VERSION
from app.models import User
from app.templating import templates

router = APIRouter(include_in_schema=False)


def legal_page(request: Request, template: str, version: str, user, db):
    # Signed-in staff see their usual header; families see theirs; visitors see "Sign in"
    family = None if user else current_family_member(request, db)
    return templates.TemplateResponse(request, template, {"user": user, "family": family, "version": version})


@router.get("/privacy")
def privacy(request: Request, user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    return legal_page(request, "privacy.html", PRIVACY_VERSION, user, db)


@router.get("/terms")
def terms(request: Request, user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    return legal_page(request, "terms.html", TERMS_VERSION, user, db)


@router.get("/accessibility")
def accessibility(request: Request, user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    return legal_page(request, "accessibility.html", ACCESSIBILITY_VERSION, user, db)
