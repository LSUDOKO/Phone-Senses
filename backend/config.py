"""Settings from the environment (see .env.example). Fails closed: a bad or unsafe setup refuses to start."""
from __future__ import annotations

import os
from dataclasses import dataclass, fields


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    env: str = "dev"                                   # dev | staging | prod
    database_url: str = "sqlite:///./phone_senses_dev.db"
    server_key: str = ""                               # signs device secrets and hashes OTPs; 32+ chars
    retention_hours: int = 24
    purge_interval_minutes: int = 60                   # each purge wakes the database (Neon free: keep this hourly)
    otp_provider: str = "dev"                          # dev | file (dev/staging only); MSG91 / Firebase plug in at otp.make_provider
    otp_file: str = ""                                 # file provider: where the stand-in "SMS network" writes
    android_app_hash: str = ""                         # SMS Retriever hash of the signed app (11 chars)
    whatsapp_transport: str = "mock"                   # mock | cloud
    whatsapp_mock_file: str = ""                       # staging: the mock also writes here (private file)
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""                      # verifies X-Hub-Signature-256 on every webhook call
    whatsapp_verify_token: str = ""
    whatsapp_bot_number: str = ""                      # digits only, for wa.me invite links
    whatsapp_api_version: str = "v21.0"
    tesseract_cmd: str = "tesseract"
    ocr_langs: str = "eng+hin"

    @classmethod
    def from_env(cls, environ: dict | None = None) -> "Settings":
        environ = os.environ if environ is None else environ
        values = {}
        for f in fields(cls):
            raw = environ.get(f.name.upper())
            if raw is not None:
                values[f.name] = int(raw) if f.type in (int, "int") else raw
        return cls(**values).checked()

    def checked(self) -> "Settings":
        if self.env not in ("dev", "staging", "prod"):
            raise ConfigError("ENV must be dev, staging or prod")
        if len(self.server_key) < 32:
            raise ConfigError("SERVER_KEY must be at least 32 characters (python -c 'import secrets; print(secrets.token_hex(32))')")
        if not 1 <= self.retention_hours <= 24 * 30:
            raise ConfigError("RETENTION_HOURS must be between 1 and 720")
        if not 5 <= self.purge_interval_minutes <= 24 * 60:
            raise ConfigError("PURGE_INTERVAL_MINUTES must be between 5 and 1440")
        if self.whatsapp_transport not in ("mock", "cloud"):
            raise ConfigError("WHATSAPP_TRANSPORT must be mock or cloud")
        if self.otp_provider == "file" and not self.otp_file:
            raise ConfigError("OTP_PROVIDER=file needs OTP_FILE")
        if self.env == "prod":
            if self.otp_provider in ("dev", "file"):
                raise ConfigError(f"the {self.otp_provider} OTP provider sends no SMS and is refused in prod")
            if self.whatsapp_transport == "mock":
                raise ConfigError("the mock WhatsApp transport is refused in prod")
        if self.whatsapp_transport == "cloud" and not all(
                (self.whatsapp_token, self.whatsapp_phone_number_id, self.whatsapp_app_secret, self.whatsapp_verify_token)):
            raise ConfigError("cloud transport needs WHATSAPP_TOKEN, _PHONE_NUMBER_ID, _APP_SECRET and _VERIFY_TOKEN")
        return self
