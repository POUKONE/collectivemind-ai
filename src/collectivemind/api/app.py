"""HTTP + WebSocket gateway. Voice routes fail closed without a valid Twilio signature."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import Connect, VoiceResponse

from collectivemind.adapters.ledger import LabLedger
from collectivemind.config import LabMode, Settings
from collectivemind.llm.base import LLMProvider
from collectivemind.llm.factory import build_llm
from collectivemind.missions.engine import MissionEngine
from collectivemind.missions.execution import ActingEngine
from collectivemind.missions.identity import Identity
from collectivemind.packs.stock import StockPack
from collectivemind.storage.store import Store
from collectivemind.tools.registry import build_registry
from collectivemind.workflows.library import Library
from collectivemind.voice.session import GREETING, VoiceSession


def build_missions(settings: Settings, store: Store) -> MissionEngine:
    """In dry_run, the code able to change anything is not even there."""
    ledger = LabLedger(store.engine, settings.stock_fixture, settings.lab_refill_minutes)
    if settings.lab_mode is not LabMode.LAB_WRITE:
        return MissionEngine(store.engine, StockPack(), ledger)
    settings.check_write(ledger.url)  # a missing allowlist must stop the start, not the first approval
    tools = build_registry(ledger, settings.check_write)
    engine = ActingEngine(store.engine, StockPack(), ledger, tools, settings.max_tool_retries)
    engine.library = Library(store.engine, engine.pack, tools)
    engine.identity = engine.library.identity = Identity(
        store.engine, engine.pack.approver, settings.manager_pin.get_secret_value(),
        settings.caller_hash_key.get_secret_value(), settings.caller_check == "number_and_pin",
    )
    return engine


def create_app(settings: Settings | None = None, llm: LLMProvider | None = None) -> FastAPI:
    settings = settings or Settings()
    llm = llm or build_llm(settings)
    db_url = settings.database_url.get_secret_value()
    store = (
        Store(db_url, settings.max_calls_per_day, settings.max_minutes_per_day, settings.max_call_seconds)
        if db_url
        else None
    )

    missions = build_missions(settings, store) if store else None

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if store:
            await asyncio.to_thread(store.purge_stale_turns)
            if missions.can_execute:
                await asyncio.to_thread(missions.resume_all)
        yield
        if store:
            store.engine.dispose()

    app = FastAPI(title="CollectiveMind AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    validator = RequestValidator(settings.twilio_auth_token.get_secret_value())
    # Signatures cover the exact URL Twilio was given, so never rebuild it from proxy headers.
    base = settings.public_base_url
    ws_url = f"{base.replace('https://', 'wss://', 1)}/voice/ws"

    async def signed_form(request: Request) -> dict[str, str]:
        if not settings.voice_configured:
            raise HTTPException(503, "voice is not configured")
        form = dict(await request.form())
        signature = request.headers.get("x-twilio-signature", "")
        if not validator.validate(base + request.url.path, form, signature):
            raise HTTPException(403, "invalid signature")
        return form

    def twiml(response: VoiceResponse) -> Response:
        return Response(str(response), media_type="application/xml")

    @app.get("/health")
    def health() -> dict:
        # Always 200: restarting the service would drop calls without repairing the database.
        database = store.ping() if store else None
        return {
            "status": "degraded" if database is False else "ok",
            "database": database,
            "lab_mode": settings.lab_mode,
            "voice_configured": settings.voice_configured,
            "llm_provider": settings.llm_provider,
        }

    @app.post("/voice")
    async def voice(request: Request) -> Response:
        form = await signed_form(request)
        response = VoiceResponse()
        if not await asyncio.to_thread(store.admit, form["CallSid"]):
            response.say("This test line has reached its daily limit. Please call again tomorrow. Goodbye.")
            response.hangup()
            return twiml(response)
        if missions.identity:
            await asyncio.to_thread(
                missions.identity.recognise, form["CallSid"], form.get("From", ""), form.get("StirVerstat", "")
            )
        connect = Connect(action=f"{base}/voice/ended")
        connect.conversation_relay(
            url=ws_url,
            welcome_greeting=GREETING,
            language="en-US",
            application_reconnect=True,
            partial_prompts=True,
            dtmf_detection=True,
            report_input_during_agent_speech="dtmf",  # by default, keys pressed while we speak are lost
        )
        response.append(connect)
        return twiml(response)

    @app.post("/voice/ended")
    async def voice_ended(request: Request) -> Response:
        """Twilio asks what to do once the relay session is over."""
        form = await signed_form(request)
        status = form.get("SessionStatus", "")
        await asyncio.to_thread(
            store.record,
            form["CallSid"],
            "session_ended",
            {"status": status, "error_code": form.get("ErrorCode")},
            f"ended:{form.get('SessionId') or form['CallSid']}",
        )
        response = VoiceResponse()
        if status == "failed":
            response.say("Sorry, we have a technical problem. Please call again in a moment.")
        response.hangup()
        return twiml(response)

    @app.post("/voice/status", status_code=204)
    async def voice_status(request: Request) -> None:
        form = await signed_form(request)
        duration = form.get("CallDuration", "")
        await asyncio.to_thread(
            store.update_status,
            form["CallSid"],
            form["CallStatus"],
            int(duration) if duration.isdigit() else None,
        )

    @app.websocket("/voice/ws")
    async def voice_ws(ws: WebSocket) -> None:
        signature = ws.headers.get("x-twilio-signature", "")
        if not settings.voice_configured or not validator.validate(ws_url, {}, signature):
            await ws.close(code=1008)  # before accept: handshake refused with 403
            return
        await ws.accept()
        await VoiceSession(ws, llm, store, missions, settings.silence_seconds).run()

    return app
