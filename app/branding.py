"""Organisation logos: checked, cleaned, made square and resized before they're stored."""
import io

from PIL import Image, UnidentifiedImageError

MAX_UPLOAD_BYTES = 2 * 1024 * 1024        # 2 MB
MAX_SIDE = 600                            # pixels; plenty for a certificate and the screen
MAX_PIXELS = 25_000_000                   # refuses "image bombs" that expand to huge sizes
ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP"}  # no SVG: it can contain scripts


class LogoError(ValueError):
    """A message that can be shown to the person uploading."""


def clean_logo(data: bytes) -> bytes:
    """Returns a fresh square PNG built from the pixels only, so any hidden metadata or payload is dropped."""
    if not data:
        raise LogoError("Logo: choose an image file to upload.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise LogoError("Logo: the file is over 2 MB. Use a smaller image.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            width, height = probe.size
            probe.verify()  # checks the file isn't damaged or disguised
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise LogoError("Logo: this file isn't an image we can read. Use a PNG, JPG or WebP.")
    if fmt not in ALLOWED_FORMATS:
        raise LogoError("Logo: use a PNG, JPG or WebP image. SVG and other formats aren't accepted.")
    if width * height > MAX_PIXELS:
        raise LogoError("Logo: the image is too large. Use one under 5,000 × 5,000 pixels.")
    if width < 64 or height < 64:
        raise LogoError("Logo: the image is too small to print clearly. Use one at least 200 pixels wide.")

    with Image.open(io.BytesIO(data)) as img:
        img = img.convert("RGBA")
    return square_png(img)


def square_png(img: Image.Image) -> bytes:
    """Makes any logo a perfect square without cutting anything off:
    trims empty transparent edges, then centres it on a transparent square with a small margin."""
    box = img.getchannel("A").getbbox()  # the area that isn't fully transparent
    if box:
        img = img.crop(box)
    side = max(img.size)
    margin = round(side * 0.04)
    canvas = Image.new("RGBA", (side + 2 * margin, side + 2 * margin), (0, 0, 0, 0))
    canvas.paste(img, ((canvas.width - img.width) // 2, (canvas.height - img.height) // 2))
    canvas.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def logo_size(png: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(png)) as img:
        return img.size
