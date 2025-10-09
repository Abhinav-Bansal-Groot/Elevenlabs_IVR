from typing import Optional
from pydantic import BaseModel


class AssistantResponse(BaseModel):
    text: str
    intent: Optional[str] = None
    metadata: Optional[dict] = None