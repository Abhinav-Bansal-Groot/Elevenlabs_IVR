import asyncio
from contextlib import suppress
from twilio.rest import Client
from app.services.tts import tts_service
from app.services.assistant import assistant
from app.core.config import settings
from app.repositories.transcript_repo import transcript_repo  


GOODBYE_KEYWORDS = ["bye", "goodbye", "see you", "hang up", "end call"]


class StreamSession:
    def __init__(self, call_sid: str, agent_config: dict):
        self.call_sid = call_sid
        self.agent_config = agent_config
        self.queue: asyncio.Queue[tuple[str, any]] = asyncio.Queue()
        self.worker_task: asyncio.Task | None = None
        self.closed = False
        self._buffer: list[str] = []
        self._current_task: asyncio.Task | None = None
        self.goodbye_pending = False

        # Buffers for partial prompts
        self._buffer: list[str] = []
        # Track LLM/processing task for cancellation on interrupt
        self._current_task: asyncio.Task | None = None

        # Store real-time transcript WebSocket clients
        self.transcript_clients: set[any] = set()
        self.transcript_log: list[dict] = []

        self.last_user_activity = asyncio.get_event_loop().time()
        self._silence_task: asyncio.Task | None = None

        # Silence settings from config
        self.silence_warning = settings.SILENCE_WARNING_SECONDS
        self.silence_hangup = settings.SILENCE_HANGUP_SECONDS

        # Track if AI is currently speaking (to pause silence timer)
        self.ai_speaking = False

    async def handle_incoming(self, data: dict, websocket):
        """
        Handle Twilio ConversationRelay events.
        Supports buffering partial prompts until 'last=True',
        and cancelling on interrupt events.
        """
        # print(f"[DEBUG EVENT] {data}")
        event_type = data.get("event") or data.get("type")
        if not self._silence_task:
            self._silence_task = asyncio.create_task(self._monitor_silence(websocket))


        # -------- Handle speech prompts --------
        if event_type == "prompt":
            self.last_user_activity = asyncio.get_event_loop().time()
            part = data.get("voicePrompt", "").strip()
            if part:
                self._buffer.append(part)

            if data.get("last", False):
                # Join all buffered fragments into one clean message
                message = " ".join(self._buffer).strip()
                self._buffer = []
                if message:
                    print(f"📝 Final transcript ({self.call_sid}): {message}")
                    await self.queue.put((message, websocket))
                    await self._broadcast_transcript({"sender": "user", "text": message})

                    # Start worker if not already running
                    if not self.worker_task or self.worker_task.done():
                        self.worker_task = asyncio.create_task(self._worker())

        # -------- Handle interrupt (barge-in) --------
        elif event_type == "interrupt":
            print(f"⚡ Interrupt received for {self.call_sid}")
            self._buffer = []
            await self._cancel_current_task()

        # -------- Handle call end --------
        elif event_type in ("stop", "session:ended"):
            print(f"🛑 Call ended ({self.call_sid})")
            await self.close()

    async def _worker(self):
        """Continuously process queued transcripts one by one."""
        while not self.closed:
            try:
                text, websocket = await self.queue.get()

                # Cancel previous response if still running
                await self._cancel_current_task()

                # Spawn new processing task
                self._current_task = asyncio.create_task(
                    self._process_prompt(text, websocket)
                )
                await self._current_task
                self._current_task = None

                self.queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"❌ Error in worker for {self.call_sid}: {e}")

    async def _process_prompt(self, text: str, websocket):
        lowered = text.lower().strip()

        # --- Step 1: Handle "no" after goodbye ---
        if self.goodbye_pending:
            if any(word in lowered for word in ["no", "nope", "nothing", "nah"]):
                await self._broadcast_transcript({"sender": "ai", "text": "Okay, ending the call. Goodbye!"})
                await self._speak_and_play("Okay, ending the call. Goodbye!", websocket)
                await asyncio.sleep(3)  # give TTS a moment to play
                await self._send_hangup(websocket)
                return
            elif any(word in lowered for word in ["yes", "yeah", "sure"]):
                self.goodbye_pending = False
                # continue normal flow
            else:
                # if not clear, confirm again
                await self._broadcast_transcript({"sender": "ai", "text": "I didn’t catch that. Do you have any other query?"})
                await self._speak_and_play("I didn’t catch that. Do you have any other query?", websocket)
                return

        # --- Step 2: Detect goodbye words ---
        if any(word in lowered for word in GOODBYE_KEYWORDS):
            self.goodbye_pending = True
            farewell_prompt = "Do you have any other query?"
            await self._broadcast_transcript({"sender": "ai", "text": farewell_prompt})
            await self._speak_and_play(farewell_prompt, websocket)
            return

        # --- Step 3: Normal processing ---
        rephrased = await assistant.rephrase_prompt(text)
        print("===> REPHRASED =", rephrased)

        ai_resp = await assistant.query_assistant(rephrased, self.agent_config)
        print(f"🤖 ===> AI: {ai_resp.text}")
        await self._broadcast_transcript({"sender": "ai", "text": ai_resp.text})
        await self._speak_and_play(ai_resp.text, websocket)


    async def _speak_and_play(self, text: str, websocket):
        # Convert response to speech (ElevenLabs TTS)
        # use agent-specific voice_id
        self.ai_speaking = True  # Pause silence detection
        voice = self.agent_config.get("voice_id")
        tts_path = await tts_service.synthesize(text, filename=None, voice_id=voice)
        public_url = f"{settings.PUBLIC_BASE_URL}/audio/{tts_path.name}"

        # Send play message to ConversationRelay
        msg_play = {
            "type": "play", 
            "source": public_url,
            # extras: "loop": 1, "preemptible": True, "interruptible": True
        }
        await websocket.send_json(msg_play)

        # Estimate playback time using audio duration if possible (or fixed 1s buffer)
        # You can enhance this later with real duration.
        await asyncio.sleep(0.5)

        self.ai_speaking = False  # Resume silence detection
        self.last_user_activity = asyncio.get_event_loop().time()  # Reset timer after speaking

    async def _send_hangup(self, websocket=None):
        """End the Twilio call via REST API."""
        try:
            print(f"📞 Sending hangup for {self.call_sid}")
            client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
            call = client.calls(self.call_sid).update(status="completed")
            print(f"✅ Call {self.call_sid} ended successfully via Twilio API.")
        except Exception as e:
            print(f"❌ Failed to hang up call {self.call_sid}: {e}")

        await self.close()

    async def _cancel_current_task(self):
        """Cancel any in-progress AI/TTS task cleanly."""
        if self._current_task:
            self._current_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._current_task
            self._current_task = None

    async def add_transcript_client(self, websocket):
        """Register a frontend WebSocket client for this call."""
        self.transcript_clients.add(websocket)
        # Send existing transcript (in case they joined mid-call)
        for entry in self.transcript_log:
            await websocket.send_json(entry)

    async def remove_transcript_client(self, websocket):
        """Remove client when it disconnects."""
        self.transcript_clients.discard(websocket)

    async def _broadcast_transcript(self, entry: dict):
        """Send new transcript message to all live WebSocket clients."""
        self.transcript_log.append(entry)
        dead_clients = []
        for ws in self.transcript_clients:
            try:
                await ws.send_json(entry)
            except Exception:
                dead_clients.append(ws)
        for ws in dead_clients:
            await self.remove_transcript_client(ws)

    async def _monitor_silence(self, websocket):
        """Monitor silence and end the call if no user response."""
        try:
            warned = False
            while not self.closed:
                await asyncio.sleep(1)

                # Skip checking if AI is speaking
                if self.ai_speaking:
                    continue

                elapsed = asyncio.get_event_loop().time() - self.last_user_activity

                # --- Warn user after silence threshold ---
                if not warned and elapsed >= self.silence_warning:
                    warned = True
                    msg = "Are you there?"
                    print(f"🤖 Silence detected ({elapsed:.1f}s): prompting user.")
                    await self._broadcast_transcript({"sender": "ai", "text": msg})
                    await self._speak_and_play(msg, websocket)

                # --- End call after extended silence ---
                elif warned and elapsed >= self.silence_hangup:
                    msg = "No response detected. Ending the call. Goodbye!"
                    print(f"📞 Ending call {self.call_sid} after {elapsed:.1f}s of silence.")
                    await self._broadcast_transcript({"sender": "ai", "text": msg})
                    await self._speak_and_play(msg, websocket)
                    await asyncio.sleep(5)  # allow TTS playback
                    await self._send_hangup(websocket)
                    return

        except asyncio.CancelledError:
            return


    async def close(self):
        """Cleanup when call ends."""
        if hasattr(self, "_silence_task") and self._silence_task:
            self._silence_task.cancel()

        self.closed = True
        await self._cancel_current_task()
        if self.worker_task:
            self.worker_task.cancel()

        # Drain queue
        while not self.queue.empty():
            self.queue.get_nowait()
            self.queue.task_done()


class StreamSessionManager:
    def __init__(self):
        self.sessions: dict[str, StreamSession] = {}

    def start_session(self, call_sid: str, agent_config: dict):
        session = StreamSession(call_sid, agent_config)
        self.sessions[call_sid] = session
        return session

    async def end_session(self, call_sid: str):
        session = self.sessions.pop(call_sid, None)
        if session:
            # 🟢 Persist transcript in MongoDB before closing
            try:
                await transcript_repo.save_transcript(
                    call_sid=call_sid,
                    twilio_no=session.agent_config.get("twilio_no"),
                    transcript_log=session.transcript_log
                )
                print(f"💾 Transcript saved for call_sid={call_sid}")
            except Exception as e:
                print(f"❌ Failed to save transcript for {call_sid}: {e}")

            await session.close()

