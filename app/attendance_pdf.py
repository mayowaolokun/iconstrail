"""Attendance PDFs: the attendance register for any filters, and a sign-in sheet for one session.

Both are A4 landscape and use the DejaVu fonts, so every learner's name prints correctly.
"""
import io
from datetime import datetime
from pathlib import Path

from fpdf import FPDF

from app.attendance import CODES, STATUSES, tally
from app.branding import logo_size
from app.templating import UK

BASE = Path(__file__).resolve().parent / "static"
FONT_DIR = BASE / "fonts"
ICON = BASE / "brand" / "icon-192.png"

JADE = (18, 133, 79)
INK = (19, 33, 43)
GREY = (59, 74, 85)
LIGHT = (240, 243, 245)
LINE = (205, 212, 216)
FILLS = {  # light fills with dark text, the same colours as on screen
    "present": ((231, 244, 237), (11, 94, 55)),
    "late": ((255, 244, 219), (122, 75, 0)),
    "absent": ((251, 234, 233), (140, 29, 23)),
    "authorised": ((232, 238, 248), (29, 59, 110)),
}

PAGE_W, MARGIN = 297, 12
USABLE = PAGE_W - 2 * MARGIN  # 273 mm
NAME_W = 52
SESSION_W = 9.5
TOTAL_WIDTHS = [12, 8, 8, 8, 9, 8]  # rate, P, L, A, AA, ?
SESSIONS_PER_BLOCK = int((USABLE - NAME_W - sum(TOTAL_WIDTHS)) // SESSION_W)  # 18


class AttendancePDF(FPDF):
    def __init__(self, footer_text: str):
        super().__init__(orientation="L", unit="mm", format="A4")
        self.footer_text = footer_text
        self.set_margins(MARGIN, MARGIN, MARGIN)
        self.set_auto_page_break(auto=True, margin=15)
        self.add_font("Sans", "", str(FONT_DIR / "DejaVuSans.ttf"))
        self.add_font("Sans", "B", str(FONT_DIR / "DejaVuSans-Bold.ttf"))
        self.set_creator("IconsTrail")
        self.set_lang("en-GB")

    def footer(self):
        self.set_y(-10)
        self.set_font("Sans", "", 7.5)
        self.set_text_color(*GREY)
        self.cell(0, 4, self.footer_text, align="L")
        self.set_x(self.l_margin)
        self.cell(0, 4, f"Page {self.page_no()} of {{nb}}", align="R")

    def fit(self, text: str, width: float) -> str:
        text = str(text)
        if self.get_string_width(text) <= width - 1.5:
            return text
        while text and self.get_string_width(text + "…") > width - 1.5:
            text = text[:-1]
        return text + "…"

    def header_block(self, org, title: str, lines: list[str]):
        x = MARGIN
        if org.logo_png:
            w_px, h_px = logo_size(org.logo_png)
            scale = min(16 / w_px, 16 / h_px)
            self.image(io.BytesIO(org.logo_png), x=x, y=MARGIN, w=w_px * scale, h=h_px * scale)
        elif ICON.exists():
            self.image(str(ICON), x=x, y=MARGIN, w=16)
        self.set_xy(x + 20, MARGIN)
        self.set_font("Sans", "B", 17)
        self.set_text_color(*INK)
        self.cell(0, 8, title)
        self.set_xy(x + 20, MARGIN + 8)
        self.set_font("Sans", "B", 10)
        self.set_text_color(*JADE)
        self.cell(0, 5, org.name)
        self.set_font("Sans", "", 8.5)
        self.set_text_color(*GREY)
        y = MARGIN + 13.5
        for line in lines:
            self.set_xy(x + 20, y)
            self.cell(0, 4.5, line)
            y += 4.5
        self.set_draw_color(*JADE)
        self.set_line_width(0.5)
        self.line(MARGIN, y + 1.5, PAGE_W - MARGIN, y + 1.5)
        self.set_line_width(0.2)
        self.set_y(y + 4)

    def heading(self, text: str, need: float = 30):
        if self.will_page_break(need):
            self.add_page()
        self.ln(2)
        self.set_font("Sans", "B", 11.5)
        self.set_text_color(*INK)
        self.cell(0, 7, text)
        self.ln(8)

    def note(self, text: str):
        self.set_font("Sans", "", 7.5)
        self.set_text_color(*GREY)
        self.multi_cell(0, 4, text)
        self.ln(1)

    def summary_boxes(self, items):
        gap = 4
        w = (USABLE - gap * (len(items) - 1)) / len(items)
        x0, y = MARGIN, self.get_y()
        for i, (label, value, hint) in enumerate(items):
            x = x0 + i * (w + gap)
            self.set_draw_color(*(JADE if i == 3 else LINE))
            self.set_line_width(0.6 if i == 3 else 0.2)
            self.rect(x, y, w, 21)
            self.set_xy(x + 3, y + 2.5)
            self.set_font("Sans", "B", 7.5)
            self.set_text_color(*GREY)
            self.cell(w - 6, 4, f"{i + 1}  {label}")
            self.set_xy(x + 3, y + 7)
            self.set_font("Sans", "B", 15)
            self.set_text_color(*INK)
            self.cell(w - 6, 7, value)
            self.set_xy(x + 3, y + 15)
            self.set_font("Sans", "", 6.8)
            self.set_text_color(*GREY)
            self.cell(w - 6, 4, self.fit(hint, w - 6))
        self.set_line_width(0.2)
        self.set_y(y + 25)

    def simple_table(self, headers, rows, widths, aligns):
        def head():
            self.set_fill_color(*LIGHT)
            self.set_draw_color(*LINE)
            self.set_font("Sans", "B", 7.5)
            self.set_text_color(*INK)
            for h, w, a in zip(headers, widths, aligns):
                self.cell(w, 6.5, h, border="B", fill=True, align=a)
            self.ln()
        head()
        for row in rows:
            if self.will_page_break(6):
                self.add_page()
                head()
            self.set_font("Sans", "", 7.5)
            self.set_text_color(*INK)
            for v, w, a in zip(row, widths, aligns):
                self.cell(w, 6, self.fit(v, w), border="B", align=a)
            self.ln()

    def code_cell(self, w, h, status):
        if status in FILLS:
            fill, text = FILLS[status]
            self.set_fill_color(*fill)
            self.set_text_color(*text)
            self.set_font("Sans", "B", 7)
            self.cell(w, h, CODES[status], border=1, align="C", fill=True)
        elif status == "unmarked":
            self.set_text_color(*GREY)
            self.set_font("Sans", "", 7)
            self.cell(w, h, "?", border=1, align="C")
        else:
            self.set_fill_color(248, 249, 250)
            self.cell(w, h, "", border=1, fill=True)


def build_attendance_pdf(*, org, ctx: dict, age_labels: dict) -> bytes:
    data, rows, names = ctx["data"], ctx["rows"], ctx["course_names"]
    period = f"{ctx['start']:%d %b %Y} to {ctx['end']:%d %b %Y}"
    pdf = AttendancePDF(f"{org.name} · Attendance · {period}")
    pdf.set_title(f"Attendance: {org.name}, {period}")
    pdf.set_author(org.name)
    pdf.add_page()

    lines = [f"{period}  ·  " + "  ·  ".join(ctx["scope"])]
    narrowed = []
    if ctx["q"]:
        narrowed.append(f'names containing "{ctx["q"]}"')
    if ctx["below"]:
        narrowed.append(f"rate below {ctx['below']}%")
    if narrowed:
        lines.append("Learner list narrowed to " + " and ".join(narrowed))
    lines.append(f"Generated {datetime.now(UK):%d %b %Y, %H:%M} with IconsTrail")
    pdf.header_block(org, "Attendance register", lines)

    s, t = data["summary"], data["totals"]
    pdf.summary_boxes([
        ("Sessions held", str(s["sessions"]), "Cancelled sessions excluded"),
        ("Learners", str(s["learners"]), "Expected or marked at least once"),
        ("Attended", str(t["attended"]), f"About {s['average']} per session" if s["average"] is not None else "Present plus late"),
        ("Attendance rate", "–" if s["rate"] is None else f"{s['rate']}%", "Authorised absences not counted"),
        ("Not marked", str(s["unmarked"]), f"{s['incomplete_sessions']} registers to finish" if s["incomplete_sessions"] else "Every register complete"),
    ])
    pdf.note(f"Marks: {t['present']} present, {t['late']} late, {t['absent']} absent, {t['authorised']} authorised absence. "
             "Attendance rate = (present + late) / (present + late + absent). "
             "Key: P present · L late · A absent · AA authorised absence · ? not marked · shaded = not expected at that session.")

    # Who may need a call
    attention = ctx.get("attention", [])
    pdf.heading(f"Needs attention ({len(attention)})", need=24)
    pdf.note(f"Learners below {ctx['attention_rate']}% (with at least 3 marks), or absent {ctx['attention_missed']} "
             "sessions in a row. Authorised absences and sessions not marked are skipped.")
    if attention:
        pdf.simple_table(
            ["Learner", "Age band", "Why", "Rate", "Last attended"],
            [[f["row"].learner.display_name, age_labels.get(f["row"].learner.age_band, "") if f["row"].learner.age_band else "",
              "; ".join(f["reasons"]), "–" if f["rate"] is None else f"{f['rate']}%",
              f"{f['last_seen_at'].astimezone(UK):%d %b %Y}" if f["last_seen_at"] else "Not in this period"] for f in attention],
            [70, 28, 115, 20, 40], ["L", "L", "L", "R", "L"])
    else:
        pdf.note("Nobody matches these rules for the period and filters chosen.")

    sessions = data["sessions"]
    if not sessions or not rows:
        pdf.heading("Learner by session")
        pdf.note("No sessions or learners match these filters.")

    # With several classes, each class gets its own grid, so every column belongs to that class
    groups = []
    track_ids = list(dict.fromkeys(sess.track_id for sess in sessions))
    if rows and len(track_ids) > 1:
        for tid in sorted(track_ids, key=lambda i: (i is None, names.get(i, "").lower())):
            group_sessions = [x for x in sessions if x.track_id == tid]
            ids = {x.id for x in group_sessions}
            group_rows = [r for r in rows if any(sid in ids for sid in r.cells)]
            if group_rows:
                groups.append((names.get(tid, "Sessions for all learners"), group_sessions, group_rows))
    elif rows:
        groups.append((None, sessions, rows))

    for group_name, group_sessions, group_rows in groups:
        ids = {x.id for x in group_sessions}
        # Totals for this grid only
        totals = {}
        for r in group_rows:
            statuses = [st for sid, st in r.cells.items() if sid in ids and st != "unmarked"]
            totals[r.learner.id] = (tally(statuses), sum(1 for sid, st in r.cells.items() if sid in ids and st == "unmarked"))
        g = tally([st for r in group_rows for sid, st in r.cells.items() if sid in ids and st != "unmarked"])
        g_unmarked = sum(u for _, u in totals.values())
        blocks = [group_sessions[i:i + SESSIONS_PER_BLOCK] for i in range(0, len(group_sessions), SESSIONS_PER_BLOCK)]
        for n, block in enumerate(blocks, 1):
            title = group_name or "Learner by session"
            if len(blocks) > 1:
                title += f" ({n} of {len(blocks)}: {block[0].starts_at.astimezone(UK):%d %b} to {block[-1].starts_at.astimezone(UK):%d %b})"
            pdf.heading(title, need=40)

            def head():
                pdf.set_fill_color(*LIGHT)
                pdf.set_draw_color(*LINE)
                pdf.set_text_color(*INK)
                pdf.set_font("Sans", "B", 7)
                y = pdf.get_y()
                pdf.cell(NAME_W, 9, "Learner", border=1, fill=True)
                for sess in block:
                    cx = pdf.get_x()
                    local = sess.starts_at.astimezone(UK)
                    pdf.rect(cx, y, SESSION_W, 9, style="DF")
                    pdf.set_font("Sans", "B", 6.3)
                    pdf.set_xy(cx, y + 1)
                    pdf.cell(SESSION_W, 3.3, f"{local:%a}", align="C")
                    pdf.set_xy(cx, y + 4.6)
                    pdf.cell(SESSION_W, 3.3, f"{local.day} {local:%b}", align="C")
                    pdf.set_xy(cx + SESSION_W, y)
                pdf.set_font("Sans", "B", 7)
                for label, w in zip(["Rate", "P", "L", "A", "AA", "?"], TOTAL_WIDTHS):
                    pdf.cell(w, 9, label, border=1, align="C", fill=True)
                pdf.ln()

            head()
            for r in group_rows:
                if pdf.will_page_break(6):
                    pdf.add_page()
                    head()
                c, unmarked = totals[r.learner.id]
                pdf.set_text_color(*INK)
                pdf.set_font("Sans", "", 7.5)
                band = age_labels.get(r.learner.age_band) if r.learner.age_band else None
                label = r.learner.display_name + (f"  ({band})" if band else "")
                pdf.cell(NAME_W, 6, pdf.fit(label, NAME_W), border=1)
                for sess in block:
                    pdf.code_cell(SESSION_W, 6, r.cells.get(sess.id))
                low = c["rate"] is not None and c["rate"] < ctx.get("attention_rate", 75)
                pdf.set_font("Sans", "B", 7.5)
                pdf.set_text_color(*((140, 29, 23) if low else INK))
                pdf.cell(TOTAL_WIDTHS[0], 6, "–" if c["rate"] is None else f"{c['rate']}%", border=1, align="R")
                pdf.set_font("Sans", "", 7.5)
                pdf.set_text_color(*INK)
                for value, w in zip([c["present"], c["late"], c["absent"], c["authorised"], unmarked], TOTAL_WIDTHS[1:]):
                    pdf.cell(w, 6, str(value), border=1, align="R")
                pdf.ln()
            pdf.set_fill_color(*LIGHT)
            pdf.set_font("Sans", "B", 7.5)
            pdf.set_text_color(*INK)
            pdf.cell(NAME_W, 6, "Attended at each session", border=1, fill=True)
            for sess in block:
                pdf.cell(SESSION_W, 6, str(data["per_session"][sess.id]["attended"]), border=1, align="C", fill=True)
            for value, w in zip(["–" if g["rate"] is None else f"{g['rate']}%", g["present"], g["late"], g["absent"],
                                 g["authorised"], g_unmarked], TOTAL_WIDTHS):
                pdf.cell(w, 6, str(value), border=1, align="R", fill=True)
            pdf.ln()
            pdf.ln(1)
            pdf.note(f"Totals on the right cover every {group_name + ' ' if group_name else ''}session in the period.")

    # Session by session
    if sessions:
        pdf.heading("Session by session", need=30)
        widths = [30, 22, 75, 22, 22, 18, 18, 18, 26, 22]
        headers = ["Date", "Time", "Session", "Expected", "Present", "Late", "Absent", "AA", "Not marked", "Rate"]

        def shead():
            pdf.set_fill_color(*LIGHT)
            pdf.set_font("Sans", "B", 7.5)
            pdf.set_text_color(*INK)
            for h, w in zip(headers, widths):
                pdf.cell(w, 6.5, h, border="B", fill=True, align="L" if h in ("Date", "Time", "Session") else "R")
            pdf.ln()

        shead()
        for sess in reversed(sessions):
            if pdf.will_page_break(6):
                pdf.add_page()
                shead()
            p = data["per_session"][sess.id]
            local = sess.starts_at.astimezone(UK)
            title = sess.title + (f" · {names[sess.track_id]}" if sess.track_id in names and ctx["show_course"] else "")
            pdf.set_font("Sans", "", 7.5)
            values = [f"{local:%a %d %b %Y}", f"{local:%H:%M}", pdf.fit(title, widths[2]), p["expected"], p["present"],
                      p["late"], p["absent"], p["authorised"], p["unmarked"], "–" if p["rate"] is None else f"{p['rate']}%"]
            for i, (v, w) in enumerate(zip(values, widths)):
                pdf.cell(w, 6, str(v), border="B", align="L" if i < 3 else "R")
            pdf.ln()

    # Breakdowns
    def pct(v):
        return "–" if v is None else f"{v}%"
    for title, items in ((f"By {ctx['W']['course']}", ctx.get("by_class", [])), ("By age band", ctx.get("by_age", []))):
        if items:
            pdf.heading(title, need=24)
            pdf.simple_table(["Group", "Learners", "Present", "Late", "Absent", "AA", "Rate"],
                             [[g["label"], g["learners"], g["present"], g["late"], g["absent"], g["authorised"], pct(g["rate"])] for g in items],
                             [110, 25, 25, 25, 25, 25, 38], ["L", "R", "R", "R", "R", "R", "R"])
    weeks = ctx.get("weeks", [])
    if weeks:
        pdf.heading("Week by week", need=24)
        pdf.simple_table(["Week of", "Sessions", "Attended", "Not marked", "Rate"],
                         [[f"{w['week']:%d %b %Y}", w["sessions"], w["attended"], w["unmarked"], pct(w["rate"])] for w in reversed(weeks)],
                         [80, 45, 45, 45, 58], ["L", "R", "R", "R", "R"])

    return bytes(pdf.output())


def build_signin_pdf(*, org, session, learners: list, course_name: str | None, age_labels: dict) -> bytes:
    """A printable sign-in sheet with names filled in, for offline use and fire registers."""
    local = session.starts_at.astimezone(UK)
    when = f"{local:%A %d %B %Y}, {local:%H:%M}" + (f" to {session.ends_at.astimezone(UK):%H:%M}" if session.ends_at else "")
    pdf = AttendancePDF(f"{org.name} · Sign-in sheet · {session.title} · {local:%d %b %Y}")
    pdf.set_title(f"Sign-in sheet: {session.title}, {local:%d %b %Y}")
    pdf.set_author(org.name)
    pdf.add_page()
    lines = [when + (f"  ·  {course_name}" if course_name else "") + (f"  ·  {session.location}" if session.location else ""),
             f"{len(learners)} learner{'' if len(learners) == 1 else 's'} expected  ·  Printed {datetime.now(UK):%d %b %Y, %H:%M}"]
    pdf.header_block(org, f"Sign-in sheet: {session.title}", lines)
    pdf.note("Tick one box for each learner. Afterwards, copy the marks into the register in IconsTrail "
             "so attendance figures stay complete. Authorised absence (AA) is for absences agreed in advance, such as illness or an appointment.")

    widths = [10, 78, 26, 22, 22, 22, 22, 71]  # no., name, age band, P, L, A, AA, signature or note
    headers = ["No.", "Learner", "Age band", "Present", "Late", "Absent", "AA", "Arrival time, signature or note"]

    def head():
        pdf.set_fill_color(*LIGHT)
        pdf.set_draw_color(*LINE)
        pdf.set_font("Sans", "B", 8)
        pdf.set_text_color(*INK)
        for h, w in zip(headers, widths):
            pdf.cell(w, 8, h, border=1, fill=True, align="C" if h in ("Present", "Late", "Absent", "AA", "No.") else "L")
        pdf.ln()

    head()
    rows = list(learners) + [None] * 4  # spare lines for anyone who turns up unexpectedly
    for i, l in enumerate(rows, 1):
        if pdf.will_page_break(9):
            pdf.add_page()
            head()
        pdf.set_font("Sans", "", 9)
        pdf.set_text_color(*INK)
        pdf.cell(widths[0], 9, str(i), border=1, align="C")
        pdf.cell(widths[1], 9, pdf.fit(l.display_name, widths[1]) if l else "", border=1)
        band = age_labels.get(l.age_band, "") if l and l.age_band else ""
        pdf.cell(widths[2], 9, band, border=1)
        for w in widths[3:7]:
            x, y = pdf.get_x(), pdf.get_y()
            pdf.cell(w, 9, "", border=1)
            pdf.rect(x + w / 2 - 2.25, y + 2.25, 4.5, 4.5)
        pdf.cell(widths[7], 9, "", border=1)
        pdf.ln()

    pdf.ln(4)
    pdf.set_font("Sans", "", 9)
    pdf.cell(0, 6, "Register taken by: ______________________________      Signature: ______________________      Time: ________")
    return bytes(pdf.output())
