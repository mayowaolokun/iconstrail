"""The Attendance page: every learner against every session, with filters, totals and downloads."""
import csv
import io
from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics import PRESETS, resolve_range
from app.attendance import (CODES, STATUSES, LearnerRow, by_group, course_names, needs_attention, overview,
                            tally, weekly)
from app.attendance_pdf import build_attendance_pdf
from app.database import get_db
from app.dependencies import get_optional_user
from app.filters import chosen_courses, course_label, course_query
from app.models import User
from app.routers.learner_pages import AGE_BANDS, active_tracks
from app.routers.pages import redirect
from app.templating import UK, templates, words

router = APIRouter(prefix="/app/attendance", include_in_schema=False)

# For example "Thu 10 Dec", for grid column headings
templates.env.filters["uk_short"] = lambda v: f"{v.astimezone(UK):%a} {v.astimezone(UK).day} {v.astimezone(UK):%b}" if v else ""

# Narrow the list to learners whose rate is below a level
RATE_FILTERS = {"": "Any rate", "90": "Below 90%", "75": "Below 75%", "50": "Below 50%"}
SORTS = {
    "name": "Name (A to Z)",
    "rate_low": "Attendance rate (lowest first)",
    "rate_high": "Attendance rate (highest first)",
    "unmarked": "Most not marked",
}
VIEWS = {"grid": "Learner by session", "sessions": "Session by session", "trends": "Trends"}
PAGE_SIZES = {"8": "8", "12": "12", "20": "20", "30": "30"}
DEFAULT_PAGE_SIZE = 12
AGE_CHOICES = {**AGE_BANDS, "none": "Not set"}


def chosen_ages(values: list[str]) -> list[str]:
    picked = [v for v in values if v in AGE_CHOICES]
    return [] if len(set(picked)) == len(AGE_CHOICES) else sorted(set(picked), key=list(AGE_CHOICES).index)


def filtered_rows(rows, q: str, below: str, sort: str):
    if q:
        needle = q.casefold()
        rows = [r for r in rows if needle in r.learner.display_name.casefold()]
    if below.isdigit():
        limit = int(below)
        rows = [r for r in rows if r.counts["rate"] is not None and r.counts["rate"] < limit]
    name = lambda r: r.learner.display_name.lower()
    if sort == "rate_low":
        rows = sorted(rows, key=lambda r: (r.counts["rate"] is None, r.counts["rate"] or 0, name(r)))
    elif sort == "rate_high":
        rows = sorted(rows, key=lambda r: (r.counts["rate"] is None, -(r.counts["rate"] or 0), name(r)))
    elif sort == "unmarked":
        rows = sorted(rows, key=lambda r: (-r.unmarked, name(r)))
    return rows


def attendance_context(db: Session, user: User, preset, start, end, track, age, q, below, sort) -> dict:
    """Everything the page, the CSV and the PDF need, worked out once with the same filters."""
    start_date, end_date, preset, range_error = resolve_range(preset, start, end)
    tracks = active_tracks(db, user.organisation_id)
    chosen = chosen_courses(track, tracks)
    ages = chosen_ages(age)
    q = q.strip()[:100]
    below = below if below in RATE_FILTERS else ""
    sort = sort if sort in SORTS else "name"
    W = words(user.organisation)

    data = overview(db, user.organisation_id, start_date, end_date, [c.id for c in chosen], ages)
    # The filters as name/value pairs: for links, downloads and hidden form fields
    filter_pairs = [("preset", preset), ("start", start_date.isoformat()), ("end", end_date.isoformat())]
    filter_pairs += [("track", str(c.id)) for c in chosen] + [("age", a) for a in ages]
    filter_pairs += [(k, v) for k, v in (("q", q), ("below", below)) if v]
    if sort != "name":
        filter_pairs.append(("sort", sort))
    filters_qs = urlencode(filter_pairs)
    # Insights from the same figures
    org = user.organisation
    names = course_names(db, {s.track_id for s in data["sessions"]})
    track_of = {s.id: s.track_id for s in data["sessions"]}
    attention = needs_attention(data, org.attention_rate, org.attention_missed)
    by_class = by_group(data, lambda row, sid: track_of[sid], {**names, None: "Sessions for all learners"})
    by_age = by_group(data, lambda row, sid: row.learner.age_band, AGE_BANDS, order=[*AGE_BANDS, None])

    scope = [course_label(chosen, W["courses"]) or f"All {W['courses']}"]
    if ages:
        scope.append("Ages: " + ", ".join(AGE_CHOICES[a] for a in ages))
    return {
        "W": W, "preset": preset, "start": start_date, "end": end_date, "range_error": range_error,
        "tracks": tracks, "chosen": chosen, "course_label": course_label(chosen, W["courses"]),
        "ages": ages, "q": q, "below": below, "sort": sort, "data": data,
        "rows": filtered_rows(data["rows"], q, below, sort),
        "course_names": names,
        "attention": attention, "attention_rate": org.attention_rate, "attention_missed": org.attention_missed,
        "weeks": weekly(data), "by_class": by_class, "by_age": by_age,
        "show_course": len(chosen) != 1,
        "filters_qs": filters_qs, "filter_pairs": filter_pairs, "scope": scope,
        "filtered": bool(chosen or ages or q or below or preset != "last_3"),
    }


@router.get("")
def attendance_page(
    request: Request,
    preset: str = "last_3",
    start: str = "",
    end: str = "",
    track: list[str] = Query(default=[]),
    age: list[str] = Query(default=[]),
    q: str = "",
    below: str = "",
    sort: str = "name",
    view: str = "grid",
    per: str = "",
    page: str = "",
    gc: str = "",
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    ctx = attendance_context(db, user, preset, start, end, track, age, q, below, sort)
    view = view if view in VIEWS else "grid"
    data, names = ctx["data"], ctx["course_names"]

    # With several classes, the grid shows one class at a time (its own sessions only), so every
    # column is relevant and many more fit on screen. "all" puts every class together.
    grid_classes = sorted({s.track_id for s in data["sessions"]}, key=lambda i: (i is None, names.get(i, "").lower()))
    key = lambda tid: "none" if tid is None else str(tid)
    if len(grid_classes) > 1:
        by_key = {key(t): t for t in grid_classes}
        if gc == "all":
            grid_class, sessions = "all", data["sessions"]
        else:
            grid_class = by_key[gc] if gc in by_key else grid_classes[0]
            sessions = [s for s in data["sessions"] if s.track_id == grid_class]
        gc_value = "all" if grid_class == "all" else key(grid_class)
    else:
        grid_class, sessions, gc_value = "single", data["sessions"], ""
    single_class = grid_class != "all"

    # Learner totals for the sessions in this grid
    ids = {s.id for s in sessions}
    grid_rows = []
    for r in data["rows"]:
        cells = {sid: st for sid, st in r.cells.items() if sid in ids}
        if not cells:
            continue
        g = LearnerRow(learner=r.learner, cells=cells,
                       counts=tally(st for st in cells.values() if st != "unmarked"),
                       unmarked=sum(1 for st in cells.values() if st == "unmarked"))
        grid_rows.append(g)
    grid_rows = filtered_rows(grid_rows, ctx["q"], ctx["below"], ctx["sort"])
    grid_totals = tally(st for r in grid_rows for st in r.cells.values() if st != "unmarked")
    grid_unmarked = sum(r.unmarked for r in grid_rows)

    # Sessions are shown a page at a time, opening on the latest
    size = int(per) if per in PAGE_SIZES else DEFAULT_PAGE_SIZE
    pages = max(1, ceil(len(sessions) / size))
    current = int(page) if page.isdigit() and 1 <= int(page) <= pages else pages
    # The latest page is always full, so earlier pages hold whatever is left at the start
    end_index = len(sessions) - (pages - current) * size
    columns = sessions[max(0, end_index - size):max(0, end_index)]

    class_qs = ctx["filters_qs"] + (f"&per={size}" if size != DEFAULT_PAGE_SIZE else "")
    base_qs = class_qs + (f"&gc={gc_value}" if gc_value else "")
    return templates.TemplateResponse(request, "attendance.html", {
        "user": user,
        **ctx,
        "presets": PRESETS,
        "age_choices": AGE_CHOICES,
        "rate_filters": RATE_FILTERS,
        "sorts": SORTS,
        "views": VIEWS,
        "view": view,
        "page_sizes": PAGE_SIZES,
        "size": size,
        "pages": pages,
        "current": current,
        "columns": columns,
        "first_index": max(0, end_index - size) + 1,
        "last_index": max(0, end_index),
        "base_qs": base_qs,
        "class_qs": class_qs,
        "grid_classes": [(key(t), names.get(t, "All learners")) for t in grid_classes],
        "grid_class": grid_class,
        "gc_value": gc_value,
        "grid_rows": grid_rows,
        "grid_totals": grid_totals,
        "grid_unmarked": grid_unmarked,
        "grid_sessions": sessions,
        "grid_show_course": not single_class,
        "statuses": STATUSES,
        "codes": CODES,
    })


def _download_name(ctx: dict, ext: str) -> str:
    return f"attendance-{ctx['start'].isoformat()}-to-{ctx['end'].isoformat()}.{ext}"


def _cell(value) -> str:
    """Stops spreadsheet programs treating a name such as '=SUM(...)' as a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/attendance.csv")
def attendance_csv(
    preset: str = "last_3", start: str = "", end: str = "",
    track: list[str] = Query(default=[]), age: list[str] = Query(default=[]),
    q: str = "", below: str = "", sort: str = "name",
    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    ctx = attendance_context(db, user, preset, start, end, track, age, q, below, sort)
    sessions, names = ctx["data"]["sessions"], ctx["course_names"]

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([f"Attendance: {user.organisation.name}",
                     f"{ctx['start']:%d %b %Y} to {ctx['end']:%d %b %Y}", " · ".join(ctx["scope"])])
    writer.writerow(["Key: P present, L late, A absent, AA authorised absence, ? not marked, blank not expected. "
                     "Rate = (present + late) / (present + late + absent)."])
    writer.writerow([])
    writer.writerow(["Learner", "Age band", "Rate %", "Present", "Late", "Absent", "Authorised absence", "Not marked"]
                    + [f"{s.starts_at.astimezone(UK):%d %b %Y %H:%M} {names.get(s.track_id, 'All learners')}" for s in sessions])
    for r in ctx["rows"]:
        c = r.counts
        writer.writerow([_cell(r.learner.display_name), AGE_CHOICES.get(r.learner.age_band or "none", ""),
                         "" if c["rate"] is None else c["rate"], c["present"], c["late"], c["absent"],
                         c["authorised"], r.unmarked]
                        + [("?" if r.cells.get(s.id) == "unmarked" else CODES.get(r.cells.get(s.id), "")) for s in sessions])
    t, per = ctx["data"]["totals"], ctx["data"]["per_session"]
    writer.writerow(["Everyone (attended at each session)", "", "" if t["rate"] is None else t["rate"],
                     t["present"], t["late"], t["absent"], t["authorised"], ctx["data"]["summary"]["unmarked"]]
                    + [per[s.id]["attended"] for s in sessions])

    return Response(
        content="﻿" + out.getvalue(),  # the marker helps Excel read names with accents correctly
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{_download_name(ctx, "csv")}"'},
    )


@router.get("/attendance.pdf")
def attendance_pdf(
    preset: str = "last_3", start: str = "", end: str = "",
    track: list[str] = Query(default=[]), age: list[str] = Query(default=[]),
    q: str = "", below: str = "", sort: str = "name",
    user: User | None = Depends(get_optional_user), db: Session = Depends(get_db),
):
    if user is None:
        return redirect("/login")
    ctx = attendance_context(db, user, preset, start, end, track, age, q, below, sort)
    pdf = build_attendance_pdf(org=user.organisation, ctx=ctx, age_labels=AGE_CHOICES)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{_download_name(ctx, "pdf")}"'},
    )
