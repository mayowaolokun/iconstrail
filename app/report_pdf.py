"""Funder impact report as a PDF, built from the same figures as the dashboard (app/analytics.py)."""
from datetime import date, datetime
from pathlib import Path

from fpdf import FPDF

BRAND_DIR = Path(__file__).resolve().parent / "static" / "brand"

JADE = (18, 133, 79)
INK = (19, 33, 43)
GREY = (59, 74, 85)
LIGHT = (240, 243, 245)
LINE = (221, 226, 229)

SUPPRESS_BELOW = 5  # groups smaller than this are shown as "<5" in shared reports
PAGE_WIDTH = 180    # A4 width (210 mm) minus 15 mm margins each side

DEFAULT_WORDS = {"Course": "Course", "Courses": "Courses", "course": "course", "courses": "courses"}


# ---------- Small helpers ----------

def safe(text) -> str:
    """The built-in PDF fonts cover Western European characters; anything else becomes '?'."""
    return str(text).encode("latin-1", "replace").decode("latin-1")


def small(count: int | None) -> str:
    if count is None:
        return "-"
    return "<5" if 0 < count < SUPPRESS_BELOW else str(count)


def pct(value: int | None) -> str:
    return "-" if value is None else f"{value}%"


def change_text(ch: dict | None) -> str:
    if not ch:
        return ""
    if ch["direction"] == "same":
        return "No change on previous period"
    sign = "+" if ch["direction"] == "up" else "-"
    text = ch["text"] if ch["text"] == "new" else f"{sign}{ch['text']}"
    return f"{text} on previous period"


class ImpactPDF(FPDF):
    def __init__(self, org_name: str, period: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.org_name = org_name
        self.period = period
        self.set_margins(15, 15, 15)
        self.set_auto_page_break(auto=True, margin=18)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*GREY)
        self.cell(0, 5, safe(f"{self.org_name} · Impact report · {self.period}"), align="L")
        self.set_x(self.l_margin)
        self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="R")

    # ----- building blocks -----

    def heading(self, text: str):
        if self.will_page_break(30):
            self.add_page()
        self.ln(4)
        self.set_font("Helvetica", "B", 13)
        self.set_text_color(*INK)
        self.cell(0, 8, safe(text))
        self.ln(9)

    def note(self, text: str):
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(*GREY)
        self.multi_cell(0, 4.5, safe(text))
        self.ln(1)

    def fit(self, text: str, width: float) -> str:
        """Shorten text with '...' so it fits in a table cell."""
        text = safe(text)
        if self.get_string_width(text) <= width - 2:
            return text
        while text and self.get_string_width(text + "...") > width - 2:
            text = text[:-1]
        return text + "..."

    def table(self, headers, rows, widths, aligns):
        def header_row():
            self.set_font("Helvetica", "B", 8.5)
            self.set_fill_color(*LIGHT)
            self.set_text_color(*INK)
            self.set_draw_color(*LINE)
            for h, w, a in zip(headers, widths, aligns):
                self.cell(w, 7, self.fit(h, w), border="B", align=a, fill=True)
            self.ln()

        header_row()
        self.set_font("Helvetica", "", 9)
        for row in rows:
            if self.will_page_break(7):
                self.add_page()
                header_row()
                self.set_font("Helvetica", "", 9)
            self.set_text_color(*INK)
            for value, w, a in zip(row, widths, aligns):
                self.cell(w, 6.5, self.fit(value, w), border="B", align=a)
            self.ln()

    def bar_chart(self, labels, values, height=48):
        if self.will_page_break(height + 12):
            self.add_page()
        x, y, w, h = self.l_margin, self.get_y(), PAGE_WIDTH, height
        top = max(values) if values and max(values) > 0 else 1
        n = max(len(values), 1)
        gap = 2.5 if n <= 12 else 1.2
        bar_w = (w - gap * (n + 1)) / n

        self.set_draw_color(*LINE)
        self.line(x, y + h, x + w, y + h)
        label_size = 7 if n <= 12 else 5.5
        for i, (label, value) in enumerate(zip(labels, values)):
            bar_h = (value / top) * (h - 7)
            bx = x + gap + i * (bar_w + gap)
            by = y + h - bar_h
            if bar_h > 0:
                self.set_fill_color(*JADE)
                self.rect(bx, by, bar_w, bar_h, style="F")
            self.set_font("Helvetica", "B", label_size)
            self.set_text_color(*INK)
            self.set_xy(bx - 1, by - 4.5)
            self.cell(bar_w + 2, 4, str(value), align="C")
            self.set_font("Helvetica", "", label_size)
            self.set_text_color(*GREY)
            self.set_xy(bx - 1.5, y + h + 1)
            self.cell(bar_w + 3, 4, safe(label), align="C")
        self.set_xy(self.l_margin, y + h + 7)

    def kpi_grid(self, items):
        """items: (label, value, change sentence). Four boxes per row."""
        cols, gap = 4, 4
        box_w = (PAGE_WIDTH - gap * (cols - 1)) / cols
        box_h = 24
        y = self.get_y()
        for i, (label, value, sub) in enumerate(items):
            col, row = i % cols, i // cols
            bx = self.l_margin + col * (box_w + gap)
            by = y + row * (box_h + gap)
            self.set_fill_color(*LIGHT)
            self.rect(bx, by, box_w, box_h, style="F")
            self.set_fill_color(*JADE)
            self.rect(bx, by, 1.2, box_h, style="F")  # brand accent on the left edge

            self.set_xy(bx + 3.5, by + 2.5)
            self.set_font("Helvetica", "", 8)
            self.set_text_color(*GREY)
            self.cell(box_w - 5, 4, self.fit(label, box_w - 5))
            self.set_xy(bx + 3.5, by + 7.5)
            self.set_font("Helvetica", "B", 17)
            self.set_text_color(*INK)
            self.cell(box_w - 5, 8, safe(value))
            if sub:
                self.set_xy(bx + 3.5, by + 17)
                self.set_font("Helvetica", "", 6.8)
                self.set_text_color(*GREY)
                self.cell(box_w - 5, 4, self.fit(sub, box_w - 5))
        rows = (len(items) + cols - 1) // cols
        self.set_xy(self.l_margin, y + rows * (box_h + gap))


# ---------- The report ----------

def build_report(*, org_name: str, start: date, end: date, course_name: str | None,
                 data: dict, changes: dict, prev_start: date, prev_end: date,
                 course_words: dict | None = None) -> bytes:
    W = course_words or DEFAULT_WORDS
    period = f"{start:%d %b %Y} to {end:%d %b %Y}"
    k = data["kpis"]

    pdf = ImpactPDF(org_name, period)
    pdf.set_title(f"Impact report: {org_name}, {period}")
    pdf.set_author(org_name)
    pdf.set_creator("IconsTrail")
    pdf.set_lang("en-GB")
    pdf.add_page()

    # Header
    logo = BRAND_DIR / "icon-192.png"
    if logo.exists():
        pdf.image(str(logo), x=15, y=13, w=18)
    pdf.set_xy(37, 13)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_text_color(*INK)
    pdf.cell(0, 9, "Impact report")
    pdf.set_xy(37, 22)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*JADE)
    pdf.cell(0, 6, safe(org_name))
    pdf.set_xy(37, 28)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(*GREY)
    scope = f"{period}  ·  {course_name}" if course_name else f"{period}  ·  All {W['courses']}"
    pdf.cell(0, 5, safe(scope))
    pdf.set_draw_color(*JADE)
    pdf.set_line_width(0.6)
    pdf.line(15, 37, 195, 37)
    pdf.set_line_width(0.2)
    pdf.set_xy(15, 39)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(*GREY)
    pdf.cell(0, 5, safe(f"Generated {datetime.now():%d %b %Y} with IconsTrail. "
                        f"Compared with {prev_start:%d %b %Y} to {prev_end:%d %b %Y}."))
    pdf.ln(6)

    # Headline figures
    pdf.heading("Headline figures")
    pdf.kpi_grid([
        ("Active learners", str(k["active_learners"]), change_text(changes.get("active_learners"))),
        ("Sessions held", str(k["sessions_held"]), "Cancelled sessions excluded"),
        ("Check-ins", str(k["check_ins"]), change_text(changes.get("check_ins"))),
        ("Attendance rate", pct(k["attendance_rate"]), change_text(changes.get("attendance_rate"))),
        ("New enrolments" if course_name else "New learners", str(k["new_learners"]),
         change_text(changes.get("new_learners"))),
        ("Milestones achieved", str(k["milestones"]), change_text(changes.get("milestones"))),
        (f"{W['Courses']} completed", str(k["completed"]),
         f"{k['certificates']} certificate{'' if k['certificates'] == 1 else 's'} issued"),
        ("Returning learners", pct(k["returning_rate"]), "Attended 2 or more sessions"),
    ])

    # Month by month
    months = data["months"]
    pdf.heading("Month by month")
    pdf.note("Check-ins (present plus late) at sessions held each month.")
    short = [datetime.strptime(m["key"], "%Y-%m").strftime("%b %y") for m in months]
    pdf.bar_chart(short, [m["check_ins"] for m in months])
    pdf.table(
        ["Month", "Active learners", "Check-ins", "New enrolments" if course_name else "New learners", "Milestones"],
        [[m["label"], m["active"], m["check_ins"], m["new"], m["milestones"]] for m in months],
        [52, 32, 32, 32, 32],
        ["L", "R", "R", "R", "R"],
    )

    # Age bands, with small groups protected
    if data["bands"]:
        pdf.heading("Age bands")
        pdf.note("Learners who attended at least once in this period, by age band. "
                 "Groups of fewer than 5 learners are shown as <5, and their rates are hidden.")
        rows = []
        for b in data["bands"]:
            hide = 0 < b["learners"] < SUPPRESS_BELOW
            rows.append([
                b["label"],
                small(b["learners"]),
                "-" if hide else pct(b["attendance_rate"]),
                "-" if hide else pct(b["progress"]),
            ])
        pdf.table(["Age band", "Active learners", "Attendance rate", "Average progress"],
                  rows, [60, 40, 40, 40], ["L", "R", "R", "R"])

    # Courses (or the organisation's word for them), with small groups protected
    if data["courses"]:
        pdf.heading(W["Courses"])
        rows = []
        for c in data["courses"]:
            hide = 0 < c["active_learners"] < SUPPRESS_BELOW
            rows.append([
                c["name"], small(c["active_learners"]), c["sessions"], c["check_ins"],
                "-" if hide else pct(c["attendance_rate"]), c["milestones"], c["completed"], c["certificates"],
            ])
        pdf.table([W["Course"], "Learners", "Sessions", "Check-ins", "Attendance", "Milestones", "Completed",
                   "Certificates"],
                  rows, [44, 17, 17, 19, 20, 20, 21, 22], ["L", "R", "R", "R", "R", "R", "R", "R"])

    # Outcomes
    out = data["outcomes"]
    pdf.heading("Enrolment outcomes")
    pdf.table(["Outcome", "Enrolments"],
              [["Completed (all milestones achieved)", out["completed"]],
               [f"Transferred to another {W['course']}", out["transferred"]],
               ["Withdrawn", out["withdrawn"]]],
              [140, 40], ["L", "R"])

    # Definitions
    pdf.heading("About these figures")
    for line in [
        "Active learners: learners who attended (present or late) at least one session in the period.",
        "Sessions held: sessions that started in the period. Cancelled sessions are never counted.",
        "Attendance rate: present plus late, as a share of all register marks taken. Learners with no mark are not counted.",
        "Milestones achieved: milestones recorded for learners during the period.",
        f"{W['Courses']} completed: enrolments marked completed, which requires every milestone on the "
        f"{W['course']} to be achieved.",
        "Certificates: certificates issued in the period that have not been revoked. Each can be "
        "checked by anyone at the verification page printed on it.",
        "Returning learners: the share of active learners who attended two or more sessions.",
        "Comparisons are with the period of the same length immediately before this one.",
        "To protect individuals, any group of fewer than 5 learners is shown as <5 and its rates are hidden. "
        "Totals are shown in full because they do not describe individuals.",
    ]:
        pdf.note(f"·  {line}")

    return bytes(pdf.output())