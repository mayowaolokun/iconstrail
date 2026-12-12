from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from app.csrf import csrf_token

BASE_DIR = Path(__file__).resolve().parent
UK = ZoneInfo("Europe/London")

templates = Jinja2Templates(directory=BASE_DIR / "templates")
templates.env.globals["csrf_token"] = csrf_token

ENROLMENT_STATUS = {
    "active": "Active",
    "completed": "Completed",
    "transferred": "Transferred",
    "withdrawn": "Withdrawn",
}

# What each organisation can call a course: key -> (singular, plural)
COURSE_TERMS = {
    "course": ("Course", "Courses"),
    "programme": ("Programme", "Programmes"),
    "class": ("Class", "Classes"),
    "club": ("Club", "Clubs"),
    "workshop": ("Workshop", "Workshops"),
}


def course_word(organisation, plural: bool = False, lower: bool = False) -> str:
    """The organisation's word for a course, e.g. course_word(user.organisation, plural=True) -> 'Programmes'."""
    key = getattr(organisation, "course_term", None) or "course"
    singular, plural_word = COURSE_TERMS.get(key, COURSE_TERMS["course"])
    word = plural_word if plural else singular
    return word.lower() if lower else word

def words(organisation) -> dict:
    """All four forms of the organisation's word for a course, for use in templates as W.Course etc."""
    return {
        "Course": course_word(organisation),
        "Courses": course_word(organisation, plural=True),
        "course": course_word(organisation, lower=True),
        "courses": course_word(organisation, plural=True, lower=True),
    }

def duration(minutes: int) -> str:
    """For example 1 hour, 45 minutes, 1 hour 30 minutes."""
    hours, mins = divmod(int(minutes), 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'' if hours == 1 else 's'}")
    if mins:
        parts.append(f"{mins} minute{'' if mins == 1 else 's'}")
    return " ".join(parts) or "0 minutes"


def uk_date(value: datetime | None) -> str:
    """For example 07 Dec 2026, in UK time."""
    return value.astimezone(UK).strftime("%d %b %Y") if value else ""


def uk_datetime(value: datetime | None) -> str:
    """For example 07 Dec 2026, 21:10, in UK time."""
    return value.astimezone(UK).strftime("%d %b %Y, %H:%M") if value else ""


def uk_day(value: datetime | None) -> str:
    """For example Sat 13 Dec 2026, in UK time."""
    return value.astimezone(UK).strftime("%a %d %b %Y") if value else ""


def uk_time(value: datetime | None) -> str:
    """For example 10:00, in UK time."""
    return value.astimezone(UK).strftime("%H:%M") if value else ""


def uk_now() -> str:
    return datetime.now(UK).strftime("%d %b %Y, %H:%M")


templates.env.filters["uk_date"] = uk_date
templates.env.filters["uk_datetime"] = uk_datetime
templates.env.filters["uk_day"] = uk_day
templates.env.filters["uk_time"] = uk_time
templates.env.filters["duration"] = duration
templates.env.globals["uk_now"] = uk_now
templates.env.globals["course_word"] = course_word
templates.env.globals["enrolment_status"] = lambda s: ENROLMENT_STATUS.get(s, s)
templates.env.globals["words"] = words


# ---------- Static files that always refresh after an update ----------
# Browsers keep CSS and JavaScript for a while. Adding ?v=<when the file last changed> to the
# address makes them fetch the new version straight after a deploy, and cache it until the next one.
_STATIC_DIR = BASE_DIR / "static"
_asset_versions: dict[str, str] = {}


def asset(path: str) -> str:
    if path not in _asset_versions:
        try:
            _asset_versions[path] = str(int((_STATIC_DIR / path).stat().st_mtime))
        except OSError:
            _asset_versions[path] = "0"
    return f"/static/{path}?v={_asset_versions[path]}"


templates.env.globals["asset"] = asset
