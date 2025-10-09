import json
import csv
import io
import asyncio
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi import HTTPException, Request, APIRouter, WebSocket
from twilio.twiml.voice_response import VoiceResponse, Connect

from app.core.config import settings
from app.repositories.storage import storage
from app.repositories.config_repo import config_repo
from app.utils.twilio_utils import verify_twilio_request
from app.services.stream_session import StreamSessionManager
from app.services.twilio_service import twilio_service
from app.repositories.transcript_repo import transcript_repo

router = APIRouter()
session_manager = StreamSessionManager()

@router.post("/incoming-call")
async def incoming_call(request: Request):
    # Verify Twilio signature in production (optional for local ngrok testing)
    if settings.VERIFY_TWILIO_SIGNATURE:
        valid = await verify_twilio_request(request)
        if not valid:
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    form = await request.form()
    caller = form.get("From")
    called_number = form.get("To")
    call_sid = form.get("CallSid")
    print(f"📞 Incoming call from {caller} → {called_number} (SID: {call_sid})")

    # Get agent config for this phone number
    agent_config = await config_repo.get_agent_config(called_number)
    if not agent_config:
         # fallback generic TwiML if number not configured
        resp = VoiceResponse()
        resp.say("This number is not configured. Goodbye.")
        return HTMLResponse(content=str(resp), status_code=200)
    

    resp = VoiceResponse()
    # Welcome greeting (plays once, then connects the realtime stream)
    greeting = agent_config.get("greeting") or f"Hello. You are connected to {agent_config.get('name', 'the assistant')}."
    resp.say(greeting)
    connect = Connect()

    # FIXED: don't prepend wss:// twice
    public_url = settings.PUBLIC_BASE_URL.replace("https://", "").replace("http://", "")
    ws_url = f"wss://{public_url}/twilio/stream?call_sid={call_sid}&to={called_number}"

    connect.conversation_relay(
        url=ws_url,
        conversation="voice"
    )
    resp.append(connect)

    # Start session so agent_config is available immediately
    agent_config["twilio_no"] = called_number  # ✅ Add this line
    session = session_manager.start_session(call_sid, agent_config)
    # 🟢 NEW: Record greeting in transcript
    # (so frontend WebSocket immediately sees the first "ai" message)
    await session._broadcast_transcript({
        "sender": "ai",
        "text": greeting
    })

    return HTMLResponse(content=str(resp), status_code=200)


@router.websocket("/twilio/stream")
async def twilio_stream(websocket: WebSocket):
    """Handle Twilio ConversationRelay / Connect Stream websocket."""
    await websocket.accept()
    params = websocket.query_params
    call_sid = params.get("call_sid")
    called_number = params.get("to")
    print(f"[STREAM] new websocket. call_sid={call_sid}, to={called_number}")

    # create or get a session for this call
    session = session_manager.sessions.get(call_sid)
    if not session:
        # attempt to create from config (in case incoming_call didn't)
        agent_config = config_repo.get_agent_config(called_number)
        if not agent_config:
            print(f"⚠️ No agent config for {called_number}")
            await websocket.close()
            return
        session = session_manager.start_session(call_sid, agent_config)

    try:
        async for raw in websocket.iter_text():
            # Twilio sends JSON messages; we parse and pass through to session
            try:
                data = json.loads(raw)
            except Exception:
                print("[STREAM] invalid json:", raw)
                continue

            # pass the event to the session; session handles transcripts/events
            await session.handle_incoming(data, websocket)

    except Exception as exc:
        print(f"❌ Stream error ({call_sid}): {exc}")
    finally:
        await session_manager.end_session(call_sid)
        # close if open
        try:
            if websocket.client_state.name != "DISCONNECTED":
                await websocket.close()
        except Exception:
            pass


@router.get("/audio/{filename}")
async def serve_audio(filename: str):
    path = storage.get_path(filename)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type="audio/mpeg") 

@router.get("/call-logs")
async def get_call_logs(phone_number: str, limit: int = 20, page: int = 1):
    """
    Get call logs for a specific Twilio number.
    Supports pagination and IST timestamp conversion.
    """
    try:
        data = await twilio_service.get_call_logs(phone_number, limit, page)
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/call-logs/export")
async def export_call_logs_csv(phone_number: str):
    """
    Export **all call logs** for a specific Twilio number to CSV.
    Example: GET /call-logs/export?phone_number=%2B12525914173
    """
    try:
        # Fetch all call logs for that number (no limit)
        data = await twilio_service.get_call_logs(phone_number, limit=None)
        calls = data.get("calls", [])

        if not calls:
            raise HTTPException(status_code=404, detail="No call logs found for this number.")

        # Prepare CSV in memory
        output = io.StringIO()
        writer = csv.writer(output)

        # CSV header
        writer.writerow([
            "Call SID",
            "From",
            "To",
            "Direction",
            "Status",
            "Duration (sec)",
            "Start Time (IST)",
            "Price (USD)"
        ])

        # Write data rows
        for c in calls:
            writer.writerow([
                c.get("sid", ""),
                c.get("from", ""),
                c.get("to", ""),
                c.get("direction", ""),
                c.get("status", ""),
                c.get("duration", ""),
                c.get("start_time", ""),
                c.get("price", ""),
            ])

        output.seek(0)

        # Stream as downloadable CSV
        filename = f"call_logs_{phone_number.replace('+', '')}.csv"
        headers = {"Content-Disposition": f"attachment; filename={filename}"}

        return StreamingResponse(output, media_type="text/csv", headers=headers)

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@router.get("/transcripts/export")
async def export_transcript_csv(call_sid: str):
    """
    Download the transcript for a specific call as CSV.
    Example: GET /transcripts/export?call_sid=CA123456789
    """
    try:
        transcript_doc = await transcript_repo.get_transcript_by_sid(call_sid)
        if not transcript_doc:
            raise HTTPException(status_code=404, detail=f"No transcript found for call_sid={call_sid}")

        transcript_log = transcript_doc.get("transcript", [])
        if not transcript_log:
            raise HTTPException(status_code=404, detail="Transcript is empty for this call.")

        # Prepare CSV in-memory
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Sender", "Message"])

        for entry in transcript_log:
            writer.writerow([entry.get("sender", ""), entry.get("text", "")])

        output.seek(0)
        filename = f"transcript_{call_sid}.csv"
        headers = {"Content-Disposition": f"attachment; filename={filename}"}

        return StreamingResponse(output, media_type="text/csv", headers=headers)

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.websocket("/transcript/live/{twilio_no}")
async def transcript_live(websocket: WebSocket, twilio_no: str):
    """
    Frontend WebSocket for live transcript streaming based on Twilio number.
    Automatically handles missing US country code (+1).
    Keeps connection alive even when no active session exists.
    """
    await websocket.accept()

    # 🧠 Normalize number to always include +1
    normalized_no = twilio_no.strip()
    if not normalized_no.startswith("+"):
        normalized_no = "+1" + normalized_no

    print(f"🌐 Transcript request for {twilio_no} (normalized to {normalized_no})")

    # 🔹 Send initial connection confirmation
    try:
        await websocket.send_json({
            "type": "connection",
            "status": "connected",
            "twilio_no": normalized_no,
            "message": "Connected to transcript stream"
        })
        print(f"✅ Connection confirmed sent to {normalized_no}")
    except Exception as e:
        print(f"❌ Failed to send connection confirmation to {normalized_no}: {e}")
        return

    current_session = None
    session_check_interval = 2.0  # Check for sessions every 2 seconds
    last_check = 0

    try:
        # Keep connection alive and monitor for sessions
        while True:
            current_time = asyncio.get_event_loop().time()
            
            # Check for new sessions periodically
            if current_time - last_check > session_check_interval:
                last_check = current_time
                
                # Find active session for this Twilio number
                session = None
                for sid, s in session_manager.sessions.items():
                    if s.agent_config and s.agent_config.get("twilio_no") == normalized_no:
                        session = s
                        break
                
                # If we found a new session and weren't connected to one before
                if session and session != current_session:
                    try:
                        current_session = session
                        await session.add_transcript_client(websocket)
                        await websocket.send_json({
                            "type": "session",
                            "status": "connected",
                            "message": f"Connected to active call for {normalized_no}"
                        })
                        print(f"🔗 Frontend connected to session for {normalized_no}")
                    except Exception as e:
                        print(f"❌ Failed to connect to session for {normalized_no}: {e}")
                        current_session = None
                
                # If session ended but we were connected to it
                elif not session and current_session:
                    try:
                        await current_session.remove_transcript_client(websocket)
                        await websocket.send_json({
                            "type": "session", 
                            "status": "disconnected",
                            "message": f"Call ended for {normalized_no}"
                        })
                        print(f"🔌 Frontend disconnected from session for {normalized_no}")
                    except Exception as e:
                        print(f"❌ Error disconnecting from session for {normalized_no}: {e}")
                    finally:
                        current_session = None

            # Handle incoming messages (keep-alive or other commands)
            try:
                # Use a short timeout to avoid blocking
                message = await asyncio.wait_for(websocket.receive_text(), timeout=1.0)
                
                # Handle different message types
                if message == "ping":
                    # Respond to ping with pong
                    await websocket.send_json({"type": "pong", "timestamp": asyncio.get_event_loop().time()})
                elif message.startswith("{"):
                    # Try to parse as JSON command
                    try:
                        data = json.loads(message)
                        if data.get("type") == "ping":
                            await websocket.send_json({"type": "pong", "timestamp": asyncio.get_event_loop().time()})
                    except json.JSONDecodeError:
                        # Invalid JSON, echo back as text
                        await websocket.send_json({"type": "echo", "message": message})
                else:
                    # Echo back any other messages as keep-alive
                    await websocket.send_json({"type": "echo", "message": message})
                    
            except asyncio.TimeoutError:
                # No message received, continue monitoring
                continue
            except Exception as e:
                # Client disconnected or error
                print(f"⚠️ Message handling error for {normalized_no}: {e}")
                break
                
    except Exception as e:
        print(f"❌ Transcript WebSocket error for {normalized_no}: {e}")
    finally:
        # 🔹 Clean up on disconnect
        if current_session:
            await current_session.remove_transcript_client(websocket)
        print(f"🔌 Transcript WebSocket disconnected for {normalized_no}")
