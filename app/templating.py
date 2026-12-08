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
templates.env.globals["uk_now"] = uk_now
templates.env.globals["enrolment_status"] = lambda s: ENROLMENT_STATUS.get(s, s)