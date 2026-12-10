"""Shared course filter: lets people pick one, several or all courses on any list or report."""
from urllib.parse import urlencode


def chosen_courses(values: list[str], courses: list) -> list:
    """The courses picked in the filter, kept only if they belong to this organisation's list.
    Picking every course is the same as picking none: no filter."""
    wanted = {int(v) for v in values if str(v).isdigit()}
    chosen = [c for c in courses if c.id in wanted]
    return [] if len(chosen) == len(courses) else chosen


def course_query(chosen: list) -> str:
    """track=1&track=4, for links that should keep the same filter (tabs, PDF downloads)."""
    return urlencode([("track", c.id) for c in chosen])


def course_label(chosen: list, plural_word: str, limit: int = 3) -> str | None:
    """Short description for headings and reports: 'Scratch, Python and Web' or '5 courses: A, B, C and 2 more'."""
    if not chosen:
        return None
    names = [c.name for c in chosen]
    if len(names) == 1:
        return names[0]
    if len(names) <= limit:
        return ", ".join(names[:-1]) + " and " + names[-1]
    return f"{len(names)} {plural_word}: " + ", ".join(names[:limit]) + f" and {len(names) - limit} more"
