# app/repositories/config_repo.py
from app.core.mongo import get_number_by_twilio_no, get_agent_by_id

class ConfigRepo:
    async def get_agent_config(self, phone_number: str):
        """Find agent config from MongoDB using Twilio number."""
        number_doc = await get_number_by_twilio_no(phone_number)
        if not number_doc:
            print(f"⚠️ No number document found for {phone_number}")
            return None

        agent_id = number_doc.get("agent_id")
        if not agent_id:
            print(f"⚠️ No agent_id found for {phone_number}")
            return None

        agent_doc = await get_agent_by_id(agent_id)
        if not agent_doc:
            print(f"⚠️ No agent found for ID {agent_id}")
            return None

        # Merge both docs
        agent_config = {
            "name": agent_doc.get("name"),
            "persona": agent_doc.get("behaviour") or agent_doc.get("persona"),
            "language": agent_doc.get("language"),
            "voice_id": agent_doc.get("voice"),
            "knowledge_scope": number_doc.get("knowledgebase") or [],
            "greeting": number_doc.get("greetings"),
            "_agent_id": str(agent_doc["_id"]),
            "_number_id": str(number_doc["_id"]),
        }

        print(f"✅ Loaded agent config for {phone_number}: {agent_config.get('name')}")
        return agent_config


config_repo = ConfigRepo()
