from pathlib import Path
from app.core.config import settings
import aiofiles


class FileStorage:
    """Simple local file storage. Replace with S3/GCS in prod."""
    def __init__(self, base_path: str):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)


    async def save_bytes(self, filename: str, data: bytes) -> Path:
        path = self.base_path / filename
        async with aiofiles.open(path, "wb") as f:
            await f.write(data)
        return path


    def get_public_url(self, filename: str) -> str:
    # For production: return S3/GCS public URL or signed URL
        return f"{settings.PUBLIC_BASE_URL}/audio/{filename}"


    def get_path(self, filename: str) -> Path:
        return self.base_path / filename


storage = FileStorage(settings.AUDIO_STORAGE_PATH)