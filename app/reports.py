from datetime import datetime

from fpdf import FPDF


def safe(value) -> str:
    return str(value).encode("latin-1", "replace").decode("latin-1")


def show(value, suffix: str = "") -> str:
    return "Not enough data yet" if value is None else f"{value}{suffix}"


def heading(pdf: FPDF, text: str) -> None:
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, safe(text), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)


def table(pdf: FPDF, header: tuple, rows: list) -> None:
    with pdf.table(first_row_as_headings=True) as t:
        row = t.row()
        for item in header:
            row.cell(safe(item))
        for values in rows:
            row = t.row()
            for item in values:
                row.cell(safe(item))


def build_funder_report(
    organisation_name: str, figures: dict, months: list, tracks: list
) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 12, safe(organisation_name), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 12)
    period = (
        f"Impact report: {figures['period_start']:%d %B %Y} "
        f"to {figures['period_end']:%d %B %Y}"
    )
    pdf.cell(0, 8, safe(period), new_x="LMARGIN", new_y="NEXT")

    heading(pdf, "Headline figures")
    table(
        pdf,
        ("Measure", "Value"),
        [
            ("Learners reached", figures["learners_reached"]),
            ("New learners", figures["new_learners"]),
            ("Sessions held", figures["sessions_held"]),
            ("Check-ins", figures["check_ins"]),
            ("Milestones achieved", figures["milestones_achieved"]),
            ("Repeat attendance", show(figures["repeat_attendance_percent"], "%")),
        ],
    )

    heading(pdf, "Monthly activity")
    table(
        pdf,
        ("Month", "Active learners", "New learners", "Check-ins", "Milestones"),
        [
            (
                datetime.strptime(m["month"], "%Y-%m").strftime("%B %Y"),
                m["active_learners"],
                m["new_learners"],
                m["check_ins"],
                m["milestones_achieved"],
            )
            for m in months
        ],
    )

    heading(pdf, "Learning tracks")
    table(
        pdf,
        ("Track", "Learners enrolled", "Milestones achieved"),
        [
            (t["track_name"], t["enrolled_learners"], t["milestones_achieved"])
            for t in tracks
            if t["is_active"]
        ],
    )

    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        0,
        5,
        safe(
            "Figures are calculated automatically from attendance and progress "
            "records in IconsTrail. No individual learner is identified in this report."
        ),
    )

    return bytes(pdf.output())