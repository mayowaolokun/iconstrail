from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics import PRESETS, change, compute, previous_range, resolve_range
from app.database import get_db
from app.filters import chosen_courses, course_label, course_query
from app.dependencies import get_optional_user
from app.models import User
from app.report_pdf import build_report
from app.routers.learner_pages import AGE_BANDS, active_tracks, progress_summary
from app.routers.pages import redirect
from app.templating import templates, words

router = APIRouter(prefix="/app/dashboard", include_in_schema=False)


COMPARE_METRICS = {
    "attendance_rate": "Attendance rate",
    "check_ins": "Check-ins",
    "sessions": "Sessions held",
    "milestones": "Milestones achieved",
    "completed": "Completed",
    "certificates": "Certificates issued",
    "active_learners": "Learners enrolled now",
}
# What each measure counts, shown under the comparison so the figures are never ambiguous
COMPARE_NOTES = {
    "attendance_rate": "Present plus late, out of all present, late and absent marks in the period. Authorised absences are not counted.",
    "check_ins": "How many times learners were marked present or late in the period.",
    "sessions": "Sessions held in the period. Cancelled sessions are not counted.",
    "milestones": "Milestones learners achieved in the period.",
    "completed": "Enrolments marked as completed in the period.",
    "certificates": "Certificates issued in the period. Revoked certificates are not counted.",
    "active_learners": "Learners enrolled today. This measure does not change with the period.",
}


def dashboard_context(db: Session, user: User, preset: str, start: str, end: str, track: list[str]) -> dict:
    """Everything the dashboard and the PDF report need, worked out once."""
    start_date, end_date, preset, range_error = resolve_range(preset, start, end)

    # One, several or all courses; only this organisation's active courses can be chosen
    tracks = active_tracks(db, user.organisation_id)
    chosen = chosen_courses(track, tracks)
    track_ids = [c.id for c in chosen]

    data = compute(db, user.organisation_id, start_date, end_date, track_ids,
                   age_bands=AGE_BANDS, progress_fn=progress_summary)
    prev_start, prev_end = previous_range(start_date, end_date)
    prev = compute(db, user.organisation_id, prev_start, prev_end, track_ids)["kpis"]

    k = data["kpis"]
    changes = {
        "active_learners": change(k["active_learners"], prev["active_learners"]),
        "check_ins": change(k["check_ins"], prev["check_ins"]),
        "attendance_rate": change(k["attendance_rate"], prev["attendance_rate"], points=True),
        "milestones": change(k["milestones"], prev["milestones"]),
        "new_learners": change(k["new_learners"], prev["new_learners"]),
    }
    return {
        "data": data, "changes": changes, "preset": preset, "start": start_date, "end": end_date,
        "prev_start": prev_start, "prev_end": prev_end, "range_error": range_error,
        "tracks": tracks, "chosen": chosen, "course_qs": course_query(chosen),
        "course_label": course_label(chosen, words(user.organisation)["courses"]),
    }


@router.get("")
def dashboard(
    request: Request,
    preset: str = "last_3",
    start: str = "",
    end: str = "",
    track: list[str] = Query(default=[]),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")

    ctx = dashboard_context(db, user, preset, start, end, track)
    data = ctx["data"]
    chart_data = {
        "months": [m["label"] for m in data["months"]],
        "active": [m["active"] for m in data["months"]],
        "check_ins": [m["check_ins"] for m in data["months"]],
        "new": [m["new"] for m in data["months"]],
        "milestones": [m["milestones"] for m in data["months"]],
        "bands": [b["label"] for b in data["bands"]],
        "band_learners": [b["learners"] for b in data["bands"]],
        "band_attendance": [b["attendance_rate"] for b in data["bands"]],
        "band_progress": [b["progress"] for b in data["bands"]],
        "outcomes": [data["outcomes"]["completed"], data["outcomes"]["transferred"], data["outcomes"]["withdrawn"]],
        "compare": {
            "names": [c["name"] for c in data["courses"]],
            "ids": [c["id"] for c in data["courses"]],
            "notes": COMPARE_NOTES,
            "metrics": {key: [c[key] for c in data["courses"]] for key in COMPARE_METRICS},
        },
    }

    return templates.TemplateResponse(request, "dashboard.html", {
        "user": user,
        "chart_data": chart_data,
        "presets": PRESETS,
        "compare_metrics": COMPARE_METRICS,
        **ctx,
    })


@router.get("/report.pdf")
def dashboard_report(
    preset: str = "last_3",
    start: str = "",
    end: str = "",
    track: list[str] = Query(default=[]),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")

    ctx = dashboard_context(db, user, preset, start, end, track)
    pdf = build_report(
        org_name=user.organisation.name,
        start=ctx["start"],
        end=ctx["end"],
        course_name=ctx["course_label"],
        data=ctx["data"],
        changes=ctx["changes"],
        prev_start=ctx["prev_start"],
        prev_end=ctx["prev_end"],
        course_words=words(user.organisation),
    )
    filename = f"iconstrail-impact-{ctx['start'].isoformat()}-to-{ctx['end'].isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )