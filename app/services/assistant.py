from typing import Optional
from app.models.schemas import AssistantResponse
import httpx
from app.core.config import  settings
from app.services.qdrant_service import qdrant_service


class AssistantService:
    
    def __init__(self, openai_api_key: Optional[str]):
        self.api_key = openai_api_key
        self.client = httpx.AsyncClient(timeout=30)

    async def rephrase_prompt(self, user_text: str) -> str:
        """Optional: use a lightweight rephrasing step to normalize the user question for better LLM answers.    
        This uses OpenAI's completion endpoint (or other LLM). If OPENAI_API_KEY not present, simple rule-based passthrough.
        """
        if not self.api_key:
        # fallback trivial normalization
            return user_text.strip().replace("\n", " ")


        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        prompt = (
            "Rephrase the following caller utterance into a concise, formal question preserving meaning."
            f"\n\nUtterance: \"{user_text}\"\n\nRephrased:"
        )
        body = {
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": prompt},],
            "max_tokens": 120,
            "temperature": 0.2,
        }
        resp = await self.client.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
        try:
            text = data["choices"][0]["message"]["content"].strip()
        except Exception:
            text = user_text
        return text


    async def query_assistant(self, prompt: str, agent_config: dict) -> AssistantResponse:
        """
        agent_config contains:
          - name
          - persona (or behavior)
          - language
          - voice_id
          - knowledge_scope (list of qdrant collections)
        """
        
        # Very minimal assistant wrapper; in production, include system role, context, conversation history
        if not self.api_key:
            # stubbed rule-based answer
            return AssistantResponse(text=f"[{agent_config.get('name')}] I heard: {prompt}")

         # Retrieve relevant documents from the agent's knowledge scopes (if any)
        context = ""
        kscope = agent_config.get("knowledge_scope") or []
        for collection in kscope:
            try:
                docs = await qdrant_service.search(collection, prompt, top_k=3)
                if docs:
                    context += f"\n-- From collection: {collection}\n"
                    for d in docs:
                        # prefer readable text field in payload
                        context += "- " + (d.get("text") or d.get("content") or str(d)) + "\n"
            except Exception as e:
                print(f"⚠️ Qdrant search error for {collection}: {e}")

        system_prompt = f"""
        You are {agent_config.get('name')}.
        Persona: {agent_config.get('persona') or agent_config.get('behavior', '')}
        Language: {agent_config.get('language', 'en')}
        Keep answers short and phone-friendly (max 30 seconds spoken).
        Use the retrieved knowledge below to ground your answers.
        {context}
        """

        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        body = {
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            "max_tokens": 400,
            "temperature": 0.3,
        }
        resp = await self.client.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"].strip()
        return AssistantResponse(text=text)


assistant = AssistantService(settings.OPENAI_API_KEY)