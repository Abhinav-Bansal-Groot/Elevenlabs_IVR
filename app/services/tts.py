# app/services/tts.py
from pathlib import Path
from typing import Optional
import uuid
from app.core.config import settings
from app.repositories.storage import storage
import httpx


class TTSService:
    def __init__(self, api_key: str, default_voice_id: Optional[str] = None):
        self.api_key = api_key
        self.default_voice_id = default_voice_id or settings.ELEVEN_VOICE_ID
        self.client = httpx.AsyncClient(timeout=60)

    async def synthesize(self, text: str, filename: Optional[str] = None, voice_id: Optional[str] = None) -> Path:
        if not self.api_key:
            raise RuntimeError("ELEVENLABS_API_KEY not set")

        if not filename:
            filename = f"tts-{uuid.uuid4().hex}.mp3"

        vid = voice_id or self.default_voice_id or "alloy"
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{vid}"
        headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        payload = {"text": text, "voice_settings": {"stability": 0.3, "similarity_boost": 0.75}}
        resp = await self.client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        audio_bytes = resp.content
        path = await storage.save_bytes(filename, audio_bytes)
        return path

tts_service = TTSService(settings.ELEVENLABS_API_KEY, settings.ELEVEN_VOICE_ID)
