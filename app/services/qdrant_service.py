# app/services/qdrant_service.py
from qdrant_client import QdrantClient
from app.core.config import settings
import httpx
import asyncio

class QdrantService:
    def __init__(self, url: str = "http://localhost:6333"):
        self.client = QdrantClient(url=url)

    async def embed_text(self, text: str) -> list[float]:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                "https://api.openai.com/v1/embeddings",
                headers={
                    "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={"model": "text-embedding-3-large", "input": text},
            )
            resp.raise_for_status()
            data = resp.json()
            return data["data"][0]["embedding"]

    async def search(self, collection: str, query: str, top_k: int = 5):
        vector = await self.embed_text(query)
        results = self.client.search(collection_name=collection, query_vector=vector, limit=top_k)
        # return payloads
        return [hit.payload for hit in results]

qdrant_service = QdrantService(settings.QDRANT_URL if hasattr(settings, "QDRANT_URL") else "http://localhost:6333")
