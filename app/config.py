from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # Database and security
    database_url: str
    secret_key: str
    session_https_only: bool = False
    base_url: str = "http://127.0.0.1:8000"

    # Email (when smtp_host is empty, emails are printed in the terminal instead)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    mail_from: str = "IconsTrail <no-reply@iconstrail.app>"


settings = Settings()