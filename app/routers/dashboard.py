from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.metrics import monthly_trends, summary, track_breakdown
from app.models import User
from app.schemas import DashboardSummary, DashboardTrends

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardSummary)
def get_dashboard(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return DashboardSummary(**summary(db, user.organisation_id))


@router.get("/trends", response_model=DashboardTrends)
def get_trends(
    months: int = Query(default=6, ge=1, le=24),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return DashboardTrends(
        months=monthly_trends(db, user.organisation_id, months),
        tracks=track_breakdown(db, user.organisation_id),
    )