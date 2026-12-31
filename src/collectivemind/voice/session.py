"""One Conversation Relay session: stream replies, yield to the caller, survive a dropped socket.

Protocol: https://www.twilio.com/docs/voice/conversationrelay/websocket-messages
"""

import asyncio
import contextlib
import logging
import re
import time

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy.exc import SQLAlchemyError

from collectivemind.llm.base import LLMProvider, Turn
from collectivemind.missions.desk import MissionDesk
from collectivemind.missions.engine import MissionEngine
from collectivemind.storage.store import Store

log = logging.getLogger(__name__)

TYPED = "(The caller typed a code on the keypad.)"
GREETING = (
    "Hello, this is CollectiveMind, an automated A.I. assistant. This is a test line. "
    "Audio is not recorded, but your words are transcribed to answer you. What do you need?"
)
SETUP_TIMEOUT = 10.0


def speech_seconds(text: str) -> float:
    """Twilio does not tell us when playback ends by default, so estimate at 150 words a minute."""
    return len(text.split()) / 2.5


class VoiceSession:
    def __init__(
        self, ws: WebSocket, llm: LLMProvider, store: Store, missions: MissionEngine, silence_seconds: float
    ):
        self.ws = ws
        self.llm = llm
        self.store = store
        self.missions = missions
        self.desk: MissionDesk | None = None
        self.silence_seconds = silence_seconds
        self.call_sid = ""
        self.typed = ""
        self.history: list[Turn] = []
        self.reply: asyncio.Task | None = None
        self.silence: asyncio.Task | None = None
        self.saving: asyncio.Task | None = None

    async def run(self) -> None:
        try:
            async with asyncio.timeout(SETUP_TIMEOUT) as self.limit:
                while True:
                    await self._handle(await self.ws.receive_json())
        except TimeoutError:
            await self._stop_talking()
            with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                if self.call_sid:
                    await self._journal("time_limit")
                    await self._say_and_end("We have reached the time limit for this call. Goodbye.")
                else:
                    await self.ws.send_json({"type": "end"})
        except WebSocketDisconnect:
            log.info("disconnected call_sid=%s", self.call_sid)
        finally:
            await self._stop_talking()

    async def _handle(self, msg: dict) -> None:
        # Transcripts are personal data: log sizes and timings, never the text.
        match msg.get("type"):
            case "setup":
                await self._setup(msg)
            case "prompt" if not msg.get("last", True):
                self._watch_silence()  # still speaking: restart the clock
            case "prompt" if msg["voicePrompt"].strip():
                await self._stop_talking()
                self.typed = ""
                await self._remember(Turn("user", self._without_secret(msg["voicePrompt"])))
                self.reply = asyncio.create_task(self._speak())
            case "dtmf" if self.desk and self.desk.wants_code:
                await self._key(msg.get("digit", ""))
            case "interrupt":
                await self._stop_talking()
                await self._keep_only_what_was_heard(msg.get("utteranceUntilInterrupt", ""))
                await self._journal("interrupt", {"after_ms": msg.get("durationUntilInterruptMs")})
                self._watch_silence()
            case "error":
                log.error("relay_error call_sid=%s %s", self.call_sid, msg.get("description"))

    async def _key(self, key: str) -> None:
        """Digits of the secret code. They never reach the model, the journal or the logs."""
        self._watch_silence()
        if key == "*":
            self.typed = ""
        elif key.isdigit():
            self.typed += key
        if not self.typed or key != "#" and len(self.typed) < len(self.missions.identity.pin):
            return
        code, self.typed = self.typed, ""
        await self._stop_talking()
        await self._remember(Turn("user", TYPED))
        self.desk.turn = self._turns()
        await self._db(self.desk.type_code, code)
        self.reply = asyncio.create_task(self._speak())

    def _without_secret(self, words: str) -> str:
        """A caller may say the code instead of typing it."""
        secret = self.desk and self.desk.wants_code and sum(c.isdigit() for c in words) >= 4
        return re.sub(r"\d", "*", words) if secret else words

    def _turns(self) -> int:
        return sum(t.role == "user" for t in self.history)

    async def _setup(self, msg: dict) -> None:
        call_sid = msg.get("callSid", "")
        remaining = await asyncio.to_thread(self.store.remaining_seconds, call_sid)
        if remaining is None:  # never admitted by /voice, or already over
            log.warning("unknown_call call_sid=%s", call_sid)
            await self.ws.send_json({"type": "end"})
            return
        self.call_sid = call_sid
        self.desk = MissionDesk(self.missions, call_sid)
        # The budget runs from admission, so reconnecting does not reset it.
        self.limit.reschedule(asyncio.get_running_loop().time() + max(remaining, 0))
        self.history = await asyncio.to_thread(self.store.load_turns, call_sid)
        resumed = msg.get("connectionType") == "reconnect" or bool(self.history)
        await self._journal("connected", {"resumed": resumed})
        if resumed:
            await self._db(self.desk._look)  # is a code still expected?
        if not resumed:
            self._watch_silence(after=GREETING)
        elif self.history and self.history[-1].role == "user":
            self.reply = asyncio.create_task(self._speak())  # the drop swallowed our answer
        else:
            await self._say("Sorry, the line dropped for a moment. Please go on.")

    async def _speak(self) -> None:
        start, first_ms, reply = time.monotonic(), None, ""
        self.desk.turn = self._turns()
        try:
            async for token in self.llm.stream_reply(self.history, self.desk):
                await self.ws.send_json({"type": "text", "token": token, "last": False})
                if first_ms is None:
                    # Server-side share only; real latency must be measured on call audio.
                    first_ms = round((time.monotonic() - start) * 1000)
                reply += token
            await self.ws.send_json({"type": "text", "token": "", "last": True})
        except WebSocketDisconnect:
            return
        except Exception as e:
            # Provider errors can quote the conversation, so log the type only.
            log.error("reply_failed call_sid=%s error=%s", self.call_sid, type(e).__name__)
            with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                await self._say("Sorry, something went wrong on my side. Please say that again.")
            return
        self._watch_silence(after=reply)
        await self._remember(Turn("assistant", reply))
        await self._journal("reply", {"first_token_ms": first_ms})

    async def _keep_only_what_was_heard(self, heard: str) -> None:
        """The model must not believe the caller heard the end of an interrupted sentence."""
        if not self.history:
            return  # greeting interrupted
        if self.history[-1].role == "assistant":
            self.history.pop()
        await self._remember(Turn("assistant", heard))

    async def _remember(self, turn: Turn) -> None:
        self.history.append(turn)
        # Shielded and awaited by _stop_talking, so a cancelled reply cannot overwrite a later save.
        self.saving = asyncio.create_task(
            self._db(self.store.save_turn, self.call_sid, len(self.history) - 1, turn)
        )
        await asyncio.shield(self.saving)

    async def _journal(self, type: str, data: dict | None = None) -> None:
        await self._db(self.store.record, self.call_sid, type, data)

    async def _db(self, fn, *args) -> None:
        """Losing a trace line must not hang up on the caller."""
        try:
            await asyncio.to_thread(fn, *args)
        except SQLAlchemyError as e:
            log.error("storage_failed call_sid=%s error=%s", self.call_sid, type(e).__name__)

    async def _say(self, text: str) -> None:
        await self.ws.send_json({"type": "text", "token": text, "last": True})
        self._watch_silence(after=text)

    async def _say_and_end(self, text: str) -> None:
        await self.ws.send_json({"type": "text", "token": text, "last": True})
        await asyncio.sleep(speech_seconds(text))
        await self.ws.send_json({"type": "end"})

    def _watch_silence(self, after: str = "") -> None:
        if self.silence and self.silence is not asyncio.current_task():
            self.silence.cancel()
        self.silence = asyncio.create_task(self._on_silence(speech_seconds(after)))

    async def _on_silence(self, playback: float) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await asyncio.sleep(playback + self.silence_seconds)
            check = "Are you still there?"
            await self.ws.send_json({"type": "text", "token": check, "last": True})
            await asyncio.sleep(speech_seconds(check) + self.silence_seconds)
            await self._journal("silence_hangup")
            await self._say_and_end("I will hang up now. Call back any time. Goodbye.")

    async def _stop_talking(self) -> None:
        for task in (self.reply, self.silence):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self.reply = self.silence = None
        if self.saving:
            await self.saving
        if self.desk:
            await self.desk.settle()
