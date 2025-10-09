# app/repositories/transcript_repo.py
from datetime import datetime
from app.core.mongo import db

class TranscriptRepo:
    async def save_transcript(self, call_sid: str, twilio_no: str, transcript_log: list[dict]):
        """Store the final transcript of a call in MongoDB."""
        if not transcript_log:
            return

        doc = {
            "call_sid": call_sid,
            "twilio_no": twilio_no,
            "transcript": transcript_log,
            "created_at": datetime.utcnow()
        }

        await db.transcripts.update_one(
            {"call_sid": call_sid},
            {"$set": doc},
            upsert=True
        )

    async def get_transcript_by_sid(self, call_sid: str):
        """Fetch transcript for a given call_sid."""
        return await db.transcripts.find_one({"call_sid": call_sid})


transcript_repo = TranscriptRepo()
