from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.metrics import (
    monthly_trends,
    report_figures,
    resolve_period,
    summary,
    track_breakdown,
)
from app.models import User
from app.reports import build_funder_report
from app.schemas import DashboardSummary, DashboardTrends

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def period_or_400(
    start_date: date | None, end_date: date | None, default_months: int
) -> tuple[datetime, datetime]:
    try:
        return resolve_period(start_date, end_date, default_months)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error


@router.get("", response_model=DashboardSummary)
def get_dashboard(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return DashboardSummary(**summary(db, user.organisation_id))


@router.get("/trends", response_model=DashboardTrends)
def get_trends(
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    start, end = period_or_400(start_date, end_date, default_months=6)
    return DashboardTrends(
        months=monthly_trends(db, user.organisation_id, start, end),
        tracks=track_breakdown(db, user.organisation_id, start, end),
    )


@router.get("/report")
def funder_report(
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    start, end = period_or_400(start_date, end_date, default_months=3)
    pdf_bytes = build_funder_report(
        organisation_name=user.organisation.name,
        figures=report_figures(db, user.organisation_id, start, end),
        months=monthly_trends(db, user.organisation_id, start, end),
        tracks=track_breakdown(db, user.organisation_id, start, end),
    )
    filename = (
        f"iconstrail-impact-report-{start:%Y-%m-%d}-to-"
        f"{end.date().fromordinal(end.date().toordinal() - 1):%Y-%m-%d}.pdf"
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )