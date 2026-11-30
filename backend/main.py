"""The Phone Senses backend: the app's API and the WhatsApp webhook.

Run (dev): ``uv run --extra backend uvicorn backend.main:app --reload`` with a .env loaded (see .env.example).
Logs carry event names only: never a phone number with a code, a message body, a screenshot or a secret.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from kinward_core import say
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import auth, bot, db, flows, otp, whatsapp
from .config import Settings
from .db import devices, otp_challenges, users
from .flows import FlowError

log = logging.getLogger("phone_senses.backend")


class NoQueryStrings(logging.Filter):
    """Access logs keep the path only: Meta's webhook handshake puts the verify token in the query."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            record.args = (*record.args[:2], str(record.args[2]).split("?", 1)[0], *record.args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(NoQueryStrings())


class PhoneIn(BaseModel):
    phone: str = Field(max_length=24)


class CodeIn(PhoneIn):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ConsentIn(BaseModel):
    agree: bool
    name: str | None = Field(default=None, max_length=40)
    lang: str = Field(default="en", pattern=r"^(en|hi)$")


class CheckIn(BaseModel):
    text: str = Field(max_length=10_000)


class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    phone: str = Field(max_length=24)


class VerifyIn(BaseModel):
    member_id: int


class FeedbackIn(BaseModel):
    verdict: str = Field(max_length=10)
    right: bool
    reason_codes: list[str] = Field(default_factory=list, max_length=10)
    note: str | None = Field(default=None, max_length=500)


class StatusIn(BaseModel):
    auto_protect: bool = False
    call_warnings: bool = False
    payment_warnings: bool = False


def create_app(settings: Settings | None = None, transport=None, otp_provider=None) -> FastAPI:
    settings = (settings or Settings.from_env()).checked()
    engine = db.connect(settings.database_url)
    transport = transport or (whatsapp.MockTransport(settings.whatsapp_mock_file) if settings.whatsapp_transport == "mock" else
                              whatsapp.CloudTransport(settings.whatsapp_token, settings.whatsapp_phone_number_id,
                                                      settings.whatsapp_api_version))
    otp_provider = otp_provider or otp.make_provider(settings.otp_provider, settings.otp_file)
    nonces = auth.Nonces()

    def purge_now() -> None:
        with engine.begin() as c:
            db.purge(c, int(time.time()), settings.retention_hours)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        async def loop():
            while True:                     # retention holds even when nobody uses the service
                purge_now()
                await asyncio.sleep(settings.purge_interval_minutes * 60)
        task = asyncio.create_task(loop())
        yield
        task.cancel()

    app = FastAPI(title="Phone Senses backend", docs_url="/docs" if settings.env == "dev" else None, redoc_url=None,
                  lifespan=lifespan)
    app.state.purge_now = purge_now
    app.state.settings, app.state.engine, app.state.transport, app.state.otp = settings, engine, transport, otp_provider

    def conn():
        with engine.begin() as c:
            yield c

    async def device_user(request: Request, c=Depends(conn)) -> dict:
        body = await request.body()
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        device = auth.check(settings.server_key, nonces, request.method, path, request.headers, body)
        row = c.execute(select(devices.c.user_id).where(devices.c.id == device)).first() if device else None
        user = flows.user_by_id(c, row.user_id) if row else None
        if user is None:
            raise HTTPException(401, "unauthorized")
        now = int(time.time())
        if (user["last_active_at"] or 0) < now - 3600:     # for 7/30-day retention; an hour's precision is plenty
            c.execute(users.update().where(users.c.id == user["id"]).values(last_active_at=now))
        return user

    def consented(user: dict = Depends(device_user)) -> dict:
        if not user["consent_at"]:
            raise HTTPException(403, {"error": "consent_required",
                                      "disclosure": say("consent.app", user["lang"], hours=settings.retention_hours)})
        return user

    @app.exception_handler(FlowError)
    async def flow_error(request: Request, exc: FlowError):
        return JSONResponse({"error": exc.key, "message": say(exc.key, "en", name="")}, status_code=400)

    @app.get("/health")
    def health():
        """For load balancers and the keep-awake ping: never touches the database, so Neon can sleep."""
        return {"ok": True}

    # --- sign in --------------------------------------------------------------------------------
    @app.post("/v1/auth/start")
    def auth_start(body: PhoneIn, c=Depends(conn)):
        phone, now = flows.norm_phone(body.phone), int(time.time())
        row = c.execute(select(otp_challenges).where(otp_challenges.c.phone == phone)).mappings().first()
        window, sends = (row["window_start"], row["sends"]) if row and now - row["window_start"] < 3600 else (now, 0)
        if sends >= auth.OTP_SENDS_PER_HOUR:
            raise HTTPException(429, "too many codes for this number; try again in an hour")
        code = auth.new_otp()
        values = dict(code_hash=auth.code_hash(settings.server_key, phone, code), expires_at=now + auth.OTP_TTL_S,
                      attempts=0, window_start=window, sends=sends + 1)
        if row:
            c.execute(otp_challenges.update().where(otp_challenges.c.phone == phone).values(**values))
        else:
            c.execute(otp_challenges.insert().values(phone=phone, **values))
        otp_provider.send(phone, otp.sms_text(code, settings.android_app_hash))
        log.info("otp sent")
        out = {"ok": True, "expires_in": auth.OTP_TTL_S}
        if settings.env == "dev" and settings.otp_provider == "dev":
            out["dev_code"] = code          # dev only: the emulator has no SMS; refused in prod by config
        return out

    @app.post("/v1/auth/verify")
    def auth_verify(body: CodeIn, c=Depends(conn)):
        phone, now = flows.norm_phone(body.phone), int(time.time())
        row = c.execute(select(otp_challenges).where(otp_challenges.c.phone == phone)).mappings().first()
        if not row or row["expires_at"] < now or row["attempts"] >= auth.OTP_ATTEMPTS:
            raise HTTPException(401, "code expired; ask for a new one")
        if not secrets.compare_digest(row["code_hash"], auth.code_hash(settings.server_key, phone, body.code)):
            c.execute(otp_challenges.update().where(otp_challenges.c.phone == phone)
                      .values(attempts=row["attempts"] + 1))
            return JSONResponse({"detail": "wrong code"}, status_code=401)    # not raised: keep the attempt count
        c.execute(otp_challenges.update().where(otp_challenges.c.phone == phone).values(expires_at=0))
        user = flows.get_or_create_user(c, phone, now)
        device_id = secrets.token_hex(16)
        c.execute(devices.insert().values(id=device_id, user_id=user["id"], created_at=now))
        log.info("device signed in")
        return {"device_id": device_id, "device_secret": auth.device_secret(settings.server_key, device_id),
                "consent_needed": not user["consent_at"]}

    # --- consent and my data --------------------------------------------------------------------
    @app.get("/v1/consent")
    def consent_text(lang: str = "en", user=Depends(device_user)):
        return {"disclosure": say("consent.app", lang, hours=settings.retention_hours),
                "agreed": bool(user["consent_at"])}

    @app.post("/v1/consent")
    def consent(body: ConsentIn, user=Depends(device_user), c=Depends(conn)):
        values = {"consent_at": int(time.time()) if body.agree else None, "lang": body.lang}
        if body.name is not None:
            values["name"] = body.name.strip() or None
        c.execute(users.update().where(users.c.id == user["id"]).values(**values))
        return {"ok": True, "agreed": body.agree}

    @app.delete("/v1/me")
    def delete_me(user=Depends(device_user), c=Depends(conn)):
        flows.delete_data(c, user["phone"])
        log.info("user data deleted")
        return {"ok": True, "deleted": True}

    # --- Check anything -------------------------------------------------------------------------
    @app.post("/v1/check")
    def check(body: CheckIn, user=Depends(consented), c=Depends(conn)):
        return flows.counted(c, flows.check_text(body.text, user["lang"]), "app", int(time.time()))

    @app.post("/v1/check/image")
    async def check_image(request: Request, user=Depends(consented), c=Depends(conn)):
        return flows.counted(c, flows.check_image(await request.body(), settings, user["lang"]), "app", int(time.time()))

    @app.post("/v1/feedback")
    def feedback(body: FeedbackIn, user=Depends(consented), c=Depends(conn)):
        flows.save_feedback(c, user, body.verdict, body.right, body.reason_codes, body.note, int(time.time()))
        return {"ok": True}

    @app.post("/v1/status")
    def status(body: StatusIn, user=Depends(device_user), c=Depends(conn)):
        """Once a day from the app: which optional protections are on (pilot metrics, no content)."""
        flows.save_status(c, user, body.auto_protect, body.call_warnings, body.payment_warnings, int(time.time()))
        return {"ok": True}

    # --- family and Kin Verify ------------------------------------------------------------------
    @app.get("/v1/family")
    def family_list(user=Depends(consented), c=Depends(conn)):
        return {"members": flows.members(c, user["id"])}

    @app.post("/v1/family")
    def family_add(body: MemberIn, user=Depends(consented), c=Depends(conn)):
        return flows.invite(c, user, body.name, body.phone, settings, int(time.time()))

    @app.delete("/v1/family/{member_id}")
    def family_remove(member_id: int, user=Depends(consented), c=Depends(conn)):
        if not flows.remove_member(c, user["id"], member_id):
            raise HTTPException(404, "not found")
        return {"ok": True}

    @app.post("/v1/verify")
    def verify_start(body: VerifyIn, user=Depends(consented), c=Depends(conn)):
        return flows.start_verify(c, user, body.member_id, transport, int(time.time()))

    @app.get("/v1/verify/{vid}")
    def verify_get(vid: int, user=Depends(consented), c=Depends(conn)):
        out = flows.verify_status(c, user, vid, int(time.time()))
        if out is None:
            raise HTTPException(404, "not found")
        return out

    @app.get("/v1/recover")
    def recover(lang: str = "en", user=Depends(device_user)):
        return flows.recover_steps(lang)

    if settings.env == "dev" and isinstance(transport, whatsapp.MockTransport):
        @app.get("/dev/whatsapp/outbox")
        def dev_outbox():
            """Dev only: what the mock would have sent, so a demo or UI test can play the family member."""
            return {"messages": transport.outbox[-50:]}

    # --- WhatsApp webhook -----------------------------------------------------------------------
    @app.get("/webhook/whatsapp")
    def webhook_verify(request: Request):
        q = request.query_params
        if (settings.whatsapp_verify_token and q.get("hub.mode") == "subscribe"
                and secrets.compare_digest(q.get("hub.verify_token", ""), settings.whatsapp_verify_token)):
            return PlainTextResponse(q.get("hub.challenge", ""))
        raise HTTPException(403, "forbidden")

    @app.post("/webhook/whatsapp")
    async def webhook(request: Request):
        body = await request.body()
        if not whatsapp.signature_ok(settings.whatsapp_app_secret, body, request.headers.get("x-hub-signature-256")):
            raise HTTPException(401, "bad signature")
        try:
            messages = whatsapp.parse(json.loads(body))
        except (ValueError, AttributeError, TypeError):
            raise HTTPException(400, "bad payload")
        now = int(time.time())
        for inc in messages:
            try:
                with engine.begin() as c:       # one transaction per message
                    bot.handle(c, inc, settings, transport, now)
            except Exception as exc:        # one bad message must not make WhatsApp retry the whole batch
                log.warning("bot error: %s", type(exc).__name__)
        return Response(status_code=200)

    return app


def __getattr__(name: str):
    """``uvicorn backend.main:app`` builds the app from the environment on first use (not at import,
    so tests can import this module without a .env)."""
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
