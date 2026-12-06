from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.csrf import csrf_token

BASE_DIR = Path(__file__).resolve().parent

templates = Jinja2Templates(directory=BASE_DIR / "templates")
templates.env.globals["csrf_token"] = csrf_token