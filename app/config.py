from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # "development" on your computer, "production" on Render (set in render.yaml)
    environment: str = "development"

    # Database and security
    database_url: str
    secret_key: str
    session_https_only: bool = False
    base_url: str = "http://127.0.0.1:8000"
    # Render sets this automatically to the service's address (https://....onrender.com)
    render_external_url: str | None = None

    # Email. Checked in this order:
    # 1. MAIL_API_KEY: Brevo's email API over HTTPS (works on every Render plan)
    # 2. SMTP_HOST: any SMTP server (Render's free plan blocks SMTP ports, paid plans allow it)
    # 3. Neither: emails are printed in the terminal, which is fine on your computer
    mail_api_key: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    mail_from: str = "IconsTrail <no-reply@iconstrail.app>"

    # Contact for privacy and support questions, shown in the legal pages, footer and homepage.
    # OPERATOR_NAME is optional: if set, the legal pages name who runs this copy; if not, "the IconsTrail project".
    contact_email: str | None = None
    operator_name: str | None = None

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, value: str) -> str:
        """Render gives postgres:// or postgresql:// addresses; SQLAlchemy needs to be told to use psycopg."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @model_validator(mode="after")
    def default_base_url(self):
        # On Render, use the service's own address unless BASE_URL was set (for example a custom domain)
        if self.base_url == "http://127.0.0.1:8000" and self.render_external_url:
            self.base_url = self.render_external_url
        self.base_url = self.base_url.rstrip("/")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    def check_production(self) -> None:
        """Refuse to start in production with unsafe settings, rather than run insecurely."""
        if not self.is_production:
            return
        problems = []
        if len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be at least 32 characters.")
        if not self.session_https_only:
            problems.append("SESSION_HTTPS_ONLY must be true.")
        if not self.base_url.startswith("https://"):
            problems.append("BASE_URL must start with https://.")
        if not (self.mail_api_key or self.smtp_host):
            problems.append("Set MAIL_API_KEY (or SMTP_HOST) so invites and password resets can be emailed.")
        if problems:
            raise RuntimeError("IconsTrail can't start in production:\n- " + "\n- ".join(problems))


settings = Settings()
settings.check_production()
