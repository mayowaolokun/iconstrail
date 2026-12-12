"""Versions and details for the privacy notice, terms and accessibility statement."""
from app.config import settings
from app.templating import templates

# Change these dates whenever the wording changes, so records show which version was agreed
PRIVACY_VERSION = "2026-12-11"
TERMS_VERSION = "2026-12-11"
ACCESSIBILITY_VERSION = "2026-12-11"

templates.env.globals["operator_name"] = settings.operator_name
templates.env.globals["contact_email"] = settings.contact_email
