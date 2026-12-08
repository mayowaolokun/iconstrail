import io

import qrcode
import qrcode.image.svg


def qr_svg(url: str) -> str:
    """An SVG QR code as text, ready to place straight into a page."""
    image = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    svg = buffer.getvalue().decode()
    return svg[svg.find("<svg"):]  # drop the XML header so it can sit inside HTML