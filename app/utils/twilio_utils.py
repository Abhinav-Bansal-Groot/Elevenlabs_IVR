from app.core.config import settings
from twilio.request_validator import RequestValidator
from fastapi import Request


async def verify_twilio_request(request: Request) -> bool:
    print("-----Request-----", request)
    if not settings.TWILIO_AUTH_TOKEN or not settings.VERIFY_TWILIO_SIGNATURE:
        return True
    validator = RequestValidator(settings.TWILIO_AUTH_TOKEN)
    # Twilio sends X-Twilio-Signature
    signature = request.headers.get("x-twilio-signature") or request.headers.get("X-Twilio-Signature")
    
    if not signature:
        return False
    # Validate using raw body + url
    url = str(request.url)
    body = await request.body()
    form = {}
    try:
        form = dict(await request.form())
    except Exception:
        pass
    
    return validator.validate(url, form, signature)