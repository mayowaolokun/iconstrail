"""Certificates: who can issue them, their verification codes, and the PDF itself."""
import io
import secrets
from pathlib import Path

import qrcode
from fpdf import FPDF

from app.branding import logo_size
from app.config import settings
from app.templating import UK

BASE_DIR = Path(__file__).resolve().parent
FONT_DIR = BASE_DIR / "static" / "fonts"     # DejaVu covers accented and non-Latin names; Great Vibes is the signature
LOGO = BASE_DIR / "static" / "brand" / "icon-192.png"

JADE = (18, 133, 79)
INK = (19, 33, 43)
GREY = (59, 74, 85)
LIGHT_JADE = (231, 244, 237)
LOGO_SIZE = 22      # mm: the IconsTrail mark
ORG_LOGO_SIZE = 27.5  # mm: the organisation's logo, a quarter larger so it reads clearly

# No 0/O, 1/I/L or 5/S, so codes are easy to read aloud and type
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRTUVWXYZ"


# ---------- Rules ----------

def new_code() -> str:
    """For example IT-7K3M-Q9XA: about 650 billion possibilities, so codes can't be guessed."""
    part = lambda: "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
    return f"IT-{part()}-{part()}"


def normalise_code(text: str) -> str:
    """Accepts codes typed with spaces, lower case or missing dashes."""
    raw = "".join(ch for ch in text.upper() if ch.isalnum())
    if raw.startswith("IT"):
        raw = raw[2:]
    return f"IT-{raw[:4]}-{raw[4:8]}" if len(raw) == 8 else ""


def can_issue(user, course) -> bool:
    """Admins (management) and the course's lead can issue and sign its certificates."""
    return user.role == "admin" or (course.lead_user_id is not None and course.lead_user_id == user.id)


def certificate_name(learner) -> str:
    """Full name in everyday order (Ada Lovelace). A nickname only if there's no first name."""
    full = " ".join(part.strip() for part in (learner.first_name, learner.last_name) if part and part.strip())
    name = full or (learner.nickname or "").strip() or learner.display_name
    # Tidy stray double spaces, but never change spelling or capitals (McDonald, van der Berg, Nnamdi)
    return " ".join(name.split())


def verify_url(code: str) -> str:
    return f"{settings.base_url.rstrip('/')}/verify/{code}"


# ---------- The PDF ----------

class CertificatePDF(FPDF):
    def __init__(self):
        super().__init__(orientation="L", unit="mm", format="A4")
        self.set_auto_page_break(auto=False)
        self.set_margins(0, 0, 0)
        self.add_font("Sans", "", str(FONT_DIR / "DejaVuSans.ttf"))
        self.add_font("Sans", "B", str(FONT_DIR / "DejaVuSans-Bold.ttf"))
        self.add_font("Sans", "I", str(FONT_DIR / "DejaVuSans-Oblique.ttf"))
        self.add_font("Serif", "B", str(FONT_DIR / "DejaVuSerif-Bold.ttf"))
        self.add_font("Serif", "I", str(FONT_DIR / "DejaVuSerif-Italic.ttf"))
        # Cursive signature font (SIL Open Font Licence), in two parts: basic Latin and extended Latin
        self.add_font("Script", "", str(FONT_DIR / "GreatVibes-Regular.ttf"))
        self.add_font("ScriptExt", "", str(FONT_DIR / "GreatVibes-Regular-LatinExt.ttf"))
        # Any character a font lacks is drawn from the next font that has it, so no name prints as "?"
        self.set_fallback_fonts(["ScriptExt", "Serif", "Sans"], exact_match=False)

    def centred(self, y: float, text: str, family: str, style: str, size: float, colour, max_width=230):
        """One centred line, shrunk to fit if it's long (for long names and course titles)."""
        self.set_font(family, style, size)
        while self.get_string_width(text) > max_width and size > 10:
            size -= 1
            self.set_font(family, style, size)
        self.set_text_color(*colour)
        self.set_xy(0, y)
        self.cell(297, size * 0.5, text, align="C")

    def qr(self, url: str, x: float, y: float, size: float):
        """Draws the QR code as vector squares, so it stays sharp when printed."""
        code = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
        code.add_data(url)
        code.make(fit=True)
        matrix = code.get_matrix()
        cell = size / len(matrix)
        self.set_fill_color(*INK)
        for row, line in enumerate(matrix):
            for col, dark in enumerate(line):
                if dark:
                    self.rect(x + col * cell, y + row * cell, cell + 0.02, cell + 0.02, style="F")


def place_logo(pdf: FPDF, png: bytes, x: float, y: float, box: float) -> None:
    """Fits a logo inside a square box, centred, never stretched or cut off.
    Stored logos are already square, so this simply fills the box; older or odd ones still fit."""
    width_px, height_px = logo_size(png)
    scale = min(box / width_px, box / height_px)
    w, h = width_px * scale, height_px * scale
    pdf.image(io.BytesIO(png), x=x + (box - w) / 2, y=y + (box - h) / 2, w=w, h=h)


def build_certificate_pdf(cert) -> bytes:
    org = cert.organisation
    pdf = CertificatePDF()
    pdf.set_title(f"Certificate: {cert.learner_name}, {cert.course_name}")
    pdf.set_author(org.name)
    pdf.set_creator("IconsTrail")
    pdf.set_lang("en-GB")
    pdf.add_page()

    # Frame: a jade border with a thin inner line
    pdf.set_draw_color(*JADE)
    pdf.set_line_width(2.2)
    pdf.rect(8, 8, 281, 194)
    pdf.set_line_width(0.4)
    pdf.rect(13, 13, 271, 184)

    # Header: IconsTrail mark top left and the organisation's square logo top right, both centred
    # on the same line; with no organisation logo, the mark sits in the centre
    org_logo = org.logo_png
    if org_logo:
        centre_y = 20 + LOGO_SIZE / 2
        if LOGO.exists():
            pdf.image(str(LOGO), x=26, y=20, w=LOGO_SIZE, h=LOGO_SIZE)
        place_logo(pdf, org_logo, x=297 - 26 - ORG_LOGO_SIZE, y=centre_y - ORG_LOGO_SIZE / 2, box=ORG_LOGO_SIZE)
    elif LOGO.exists():
        pdf.image(str(LOGO), x=(297 - LOGO_SIZE) / 2, y=20, w=LOGO_SIZE, h=LOGO_SIZE)
    pdf.centred(44, org.name.upper(), "Sans", "B", 11, JADE)

    # Main text
    pdf.centred(58, "Certificate of Completion", "Serif", "B", 34, INK)
    pdf.set_fill_color(*JADE)
    pdf.rect(128.5, 77, 40, 0.8, style="F")
    pdf.centred(86, "This certifies that", "Sans", "", 13, GREY)
    pdf.centred(97, cert.learner_name, "Serif", "B", 30, JADE)
    # Worded to suit any course, class, club, workshop or programme
    pdf.centred(116, "has successfully completed", "Sans", "", 13, GREY)
    pdf.centred(126, cert.course_name, "Sans", "B", 18, INK)
    plural = "milestone" if cert.milestone_count == 1 else "milestones"
    completed = cert.completed_at.astimezone(UK).strftime("%d %B %Y")
    pdf.centred(140, f"achieving all {cert.milestone_count} {plural}, on {completed}", "Sans", "", 12, GREY)

    # Signature, bottom left, in a cursive hand (shrinks to fit a long name)
    size = 30
    pdf.set_font("Script", "", size)
    while pdf.get_string_width(cert.signer_name) > 86 and size > 16:
        size -= 1
        pdf.set_font("Script", "", size)
    pdf.set_text_color(*INK)
    pdf.set_xy(30, 157)
    pdf.cell(90, 14, cert.signer_name, align="C")
    pdf.set_draw_color(*GREY)
    pdf.set_line_width(0.3)
    pdf.line(30, 172, 120, 172)
    pdf.set_xy(30, 174)
    pdf.set_font("Sans", "B", 10)
    pdf.cell(90, 5, cert.signer_name, align="C")
    pdf.set_xy(30, 179.5)
    pdf.set_font("Sans", "", 9)
    pdf.set_text_color(*GREY)
    pdf.cell(90, 5, cert.signer_title or org.name, align="C")

    # Verification, bottom right
    pdf.qr(verify_url(cert.code), x=238, y=152, size=30)
    pdf.set_xy(150, 158)
    pdf.set_font("Sans", "", 8.5)
    pdf.set_text_color(*GREY)
    pdf.multi_cell(83, 4.5, "Check this certificate is genuine by scanning the code or visiting",
                   align="R")
    pdf.set_xy(150, pdf.get_y())
    pdf.set_font("Sans", "B", 8.5)
    pdf.set_text_color(*INK)
    pdf.cell(83, 4.5, f"{settings.base_url.rstrip('/')}/verify", align="R")
    pdf.set_xy(150, pdf.get_y() + 6)
    pdf.set_font("Sans", "B", 12)
    pdf.set_text_color(*JADE)
    pdf.cell(83, 6, cert.code, align="R")

    # Footer
    issued = cert.issued_at.astimezone(UK).strftime("%d %B %Y")
    pdf.centred(188, f"Issued {issued} · IconsTrail", "Sans", "", 7.5, GREY)

    if cert.revoked_at is not None:
        # A revoked certificate can still be opened by staff, but it's clearly marked
        pdf.set_text_color(179, 38, 30)
        pdf.set_font("Sans", "B", 60)
        with pdf.rotation(25, 148.5, 105):
            pdf.set_xy(0, 95)
            pdf.cell(297, 20, "REVOKED", align="C")

    return bytes(pdf.output())
