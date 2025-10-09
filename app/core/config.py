from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    OPENAI_API_KEY: Optional[str]
    # DEEPGRAM_API_KEY: Optional[str]
    ELEVENLABS_API_KEY: Optional[str]
    TWILIO_AUTH_TOKEN: Optional[str]
    TWILIO_ACCOUNT_SID: Optional[str]
    PUBLIC_BASE_URL: Optional[str]
    QDRANT_URL:Optional[str]

    SILENCE_WARNING_SECONDS: int = 10
    SILENCE_HANGUP_SECONDS: int = 20


    AUDIO_STORAGE_PATH: str = "./audio_store"
    VERIFY_TWILIO_SIGNATURE: bool = False
    TRANSCRIBE_MODEL: str = "general"
    ELEVEN_VOICE_ID: Optional[str] = None # default voice id in ElevenLabs

    # MongoDB
    MONGO_URI: str
    MONGO_DB_NAME: str


    class Config:
        env_file = ".env"


settings = Settings()
Path(settings.AUDIO_STORAGE_PATH).mkdir(parents=True, exist_ok=True)
