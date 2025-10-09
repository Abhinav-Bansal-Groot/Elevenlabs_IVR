# app/core/mongo.py
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from app.core.config import settings

# MongoDB connection
MONGO_URI = settings.MONGO_URI
DB_NAME = settings.MONGO_DB_NAME

client = AsyncIOMotorClient(MONGO_URI)
db = client[DB_NAME]


async def get_agent_by_id(agent_id: str):
    """Fetch agent document by _id, handling both string and ObjectId cases."""
    try:
        # Convert to ObjectId if possible
        oid = ObjectId(agent_id)
        query = {"_id": oid}
    except Exception:
        # In case it's already stored as a string (rare case)
        query = {"_id": agent_id}

    agent = await db.agents.find_one(query)
    return agent


async def get_number_by_twilio_no(twilio_number: str):
    """Fetch number document by its Twilio number (+ prefixed)."""
    normalized = twilio_number.strip()
    if not normalized.startswith("+"):
        normalized = "+" + normalized

    number = await db.numbers.find_one({"twilio_no": normalized})
    return number
