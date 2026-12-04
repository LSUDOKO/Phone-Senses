"""The Phone Senses backend: the app's API and the WhatsApp webhook.

Run (dev): ``uv run --group backend uvicorn backend.main:app --reload`` with a .env loaded (see .env.example).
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
from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError

from . import auth, bot, db, flows, otp, whatsapp
from .config import Settings
from .db import devices, invite_codes, otp_challenges, users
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


class InviteIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)


class GoogleIn(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096)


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


def create_app(settings: Settings | None = None, transport=None, otp_provider=None, google_verifier=None) -> FastAPI:
    settings = (settings or Settings.from_env()).checked()
    engine = db.connect(settings.database_url)
    if settings.whatsapp_transport == "off":
        transport = None                                 # no family invites, Kin Verify or bot until Meta is set up
    else:
        transport = transport or (whatsapp.MockTransport(settings.whatsapp_mock_file) if settings.whatsapp_transport == "mock" else
                              whatsapp.CloudTransport(settings.whatsapp_token, settings.whatsapp_phone_number_id,
                                                      settings.whatsapp_api_version))
    methods = settings.sign_in_methods
    otp_provider = (otp_provider or otp.make_provider(settings.otp_provider, settings.otp_file)) if "sms" in methods else None
    if "google" in methods:
        google_verifier = google_verifier or auth.GoogleVerifier(settings.google_client_id_list)
    throttle = auth.Throttle()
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
        request.state.lang = user["lang"]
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
        lang = getattr(request.state, "lang", "en")
        return JSONResponse({"error": exc.key, "message": say(exc.key, lang, name="")}, status_code=400)

    def issue_device(c, user: dict, now: int) -> dict:
        device_id = secrets.token_hex(16)
        c.execute(devices.insert().values(id=device_id, user_id=user["id"], created_at=now))
        log.info("device signed in")
        return {"device_id": device_id, "device_secret": auth.device_secret(settings.server_key, device_id),
                "consent_needed": not user["consent_at"], "name_needed": not user["name"]}

    def client_key(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    @app.get("/v1/auth/methods")
    def auth_methods():
        """How this server lets people sign in, so the app shows only those (pilot: invite codes)."""
        return {"methods": sorted(methods)}

    @app.post("/v1/auth/invite")
    def auth_invite(body: InviteIn, request: Request, c=Depends(conn)):
        """Pilot sign-in with a single-use invite code. It creates a NEW account with no phone number, so a code
        can never open someone else's data, and the account can't merge with a WhatsApp-verified identity."""
        if "invite" not in methods:
            raise HTTPException(404, "not found")
        who, now = client_key(request), int(time.time())
        if throttle.blocked(who):
            raise HTTPException(429, "too many attempts; try again in 15 minutes")
        row = c.execute(select(invite_codes).where(
            invite_codes.c.code_hash == auth.invite_hash(settings.server_key, body.code))).mappings().first()
        if not row or row["used_at"] is not None or row["expires_at"] < now:
            throttle.fail(who)
            log.info("invite refused")
            return JSONResponse({"detail": "code not valid"}, status_code=401)   # same answer for all three cases
        user_id = c.execute(users.insert().values(lang="en", created_at=now)).inserted_primary_key[0]
        claimed = c.execute(invite_codes.update().where(invite_codes.c.id == row["id"], invite_codes.c.used_at.is_(None))
                            .values(used_at=now, user_id=user_id)).rowcount
        if claimed != 1:                                  # used by a parallel request: undo the account
            throttle.fail(who)
            raise HTTPException(401, "code not valid")
        return issue_device(c, flows.user_by_id(c, user_id), now)

    @app.post("/v1/auth/google")
    def auth_google(body: GoogleIn, request: Request, c=Depends(conn)):
        """Optional: Google's signed ID token. The account is keyed by Google's account id only (no email)."""
        if "google" not in methods:
            raise HTTPException(404, "not found")
        who, now = client_key(request), int(time.time())
        if throttle.blocked(who):
            raise HTTPException(429, "too many attempts; try again in 15 minutes")
        sub = google_verifier(body.id_token)
        if not sub:
            throttle.fail(who)
            return JSONResponse({"detail": "sign-in not accepted"}, status_code=401)
        user = c.execute(select(users).where(users.c.google_sub == sub)).mappings().first()
        if user is None:
            c.execute(users.insert().values(lang="en", created_at=now, google_sub=sub))
            user = c.execute(select(users).where(users.c.google_sub == sub)).mappings().first()
        return issue_device(c, dict(user), now)

    @app.get("/health")
    def health():
        """For load balancers and the keep-awake ping: never touches the database, so Neon can sleep."""
        return {"ok": True}

    # --- sign in --------------------------------------------------------------------------------
    @app.post("/v1/auth/start")
    def auth_start(body: PhoneIn, c=Depends(conn)):
        if "sms" not in methods:
            raise HTTPException(404, "not found")
        phone, now = flows.norm_phone(body.phone), int(time.time())
        code = auth.new_otp()
        values = dict(code_hash=auth.code_hash(settings.server_key, phone, code), expires_at=now + auth.OTP_TTL_S,
                      attempts=0)
        # One conditional UPDATE, so parallel requests can't all read "4 sent" and each send a fifth code.
        ch = otp_challenges.c
        this_hour = ch.window_start > now - 3600
        sent = c.execute(otp_challenges.update()
                         .where(ch.phone == phone, ~this_hour | (ch.sends < auth.OTP_SENDS_PER_HOUR))
                         .values(**values, window_start=case((this_hour, ch.window_start), else_=now),
                                 sends=case((this_hour, ch.sends + 1), else_=1))).rowcount
        if sent != 1:
            try:
                with c.begin_nested():
                    c.execute(otp_challenges.insert().values(phone=phone, window_start=now, sends=1, **values))
            except IntegrityError:          # the number has a challenge: this hour's codes are used up
                raise HTTPException(429, "too many codes for this number; try again in an hour") from None
        otp_provider.send(phone, otp.sms_text(code, settings.android_app_hash))
        log.info("otp sent")
        out = {"ok": True, "expires_in": auth.OTP_TTL_S}
        if settings.env == "dev" and settings.otp_provider == "dev":
            out["dev_code"] = code          # dev only: the emulator has no SMS; refused in prod by config
        return out

    @app.post("/v1/auth/verify")
    def auth_verify(body: CodeIn, c=Depends(conn)):
        if "sms" not in methods:
            raise HTTPException(404, "not found")
        phone, now = flows.norm_phone(body.phone), int(time.time())
        ch = otp_challenges.c
        live = (ch.phone == phone) & (ch.expires_at >= now)
        # Count the attempt before comparing, in one conditional UPDATE: parallel guesses each take one of the
        # OTP_ATTEMPTS, instead of all reading "0 tries so far" and getting unlimited guesses at the code.
        if c.execute(otp_challenges.update().where(live, ch.attempts < auth.OTP_ATTEMPTS)
                     .values(attempts=ch.attempts + 1)).rowcount != 1:
            raise HTTPException(401, "code expired; ask for a new one")
        row = c.execute(select(otp_challenges).where(ch.phone == phone)).mappings().first()
        if not secrets.compare_digest(row["code_hash"], auth.code_hash(settings.server_key, phone, body.code)):
            return JSONResponse({"detail": "wrong code"}, status_code=401)    # not raised: keep the attempt count
        if c.execute(otp_challenges.update().where(live, ch.code_hash == row["code_hash"])
                     .values(expires_at=0)).rowcount != 1:                     # used by a parallel request
            raise HTTPException(401, "code expired; ask for a new one")
        return issue_device(c, flows.get_or_create_user(c, phone, now), now)

    # --- consent and my data --------------------------------------------------------------------
    @app.get("/v1/consent")
    def consent_text(lang: str = "en", user=Depends(device_user)):
        return {"disclosure": say("consent.app", lang, hours=settings.retention_hours),
                "agreed": bool(user["consent_at"])}

    @app.post("/v1/consent")
    def consent(body: ConsentIn, request: Request, user=Depends(device_user), c=Depends(conn)):
        values = {"consent_at": int(time.time()) if body.agree else None, "lang": body.lang}
        if body.name is not None:
            values["name"] = body.name.strip() or None
        if body.agree and not user["phone"] and not values.get("name", user["name"]):
            # No phone number to show family: Kin Verify needs the name they know this person by.
            request.state.lang = body.lang
            raise FlowError("error.name_required")
        c.execute(users.update().where(users.c.id == user["id"]).values(**values))
        return {"ok": True, "agreed": body.agree}

    @app.delete("/v1/me")
    def delete_me(user=Depends(device_user), c=Depends(conn)):
        flows.delete_data(c, phone=user["phone"], user_id=user["id"])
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

    if settings.env == "dev":
        @app.post("/dev/invites")
        def dev_invite(c=Depends(conn)):
            """Dev only: a fresh invite code, so UI tests can sign in the way pilot families do."""
            code = auth.new_invite()
            now = int(time.time())
            c.execute(invite_codes.insert().values(code_hash=auth.invite_hash(settings.server_key, code),
                                                   label="dev", created_at=now, expires_at=now + 3600))
            return {"code": code}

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
        if transport is None:
            raise HTTPException(503, "WhatsApp is not set up on this server")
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
