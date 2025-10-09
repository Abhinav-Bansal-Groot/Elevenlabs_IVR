# app/services/twilio_service.py
from twilio.rest import Client
from app.core.config import settings
from datetime import datetime
import pytz


class TwilioService:
    def __init__(self):
        if not settings.TWILIO_ACCOUNT_SID or not settings.TWILIO_AUTH_TOKEN:
            raise RuntimeError("Twilio credentials not configured")
        self.client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)

    async def get_call_logs(self, phone_number: str, limit: int | None = 20, page: int = 1):
        """
        Fetch call logs for a specific Twilio number.
        - If `limit` is None → fetch all logs (for CSV export).
        - Otherwise → apply pagination and return metadata.
        Converts timestamps from UTC → IST.
        """

        ist = pytz.timezone("Asia/Kolkata")

        # ✅ Fetch both incoming and outgoing calls
        incoming_calls = self.client.calls.list(to=phone_number)
        outgoing_calls = self.client.calls.list(from_=phone_number)
        all_calls = incoming_calls + outgoing_calls

        # ✅ Sort newest first
        all_calls.sort(key=lambda x: x.start_time or datetime.min, reverse=True)

        total_count = len(all_calls)

        # ✅ Apply pagination if limit is set
        if limit:
            offset = (page - 1) * limit
            paginated_calls = all_calls[offset: offset + limit]
        else:
            paginated_calls = all_calls  # for CSV export

        call_data = []
        for call in paginated_calls:
            from_number = (
                getattr(call, "from_", None)
                or getattr(call, "from_formatted", None)
                or getattr(call, "_properties", {}).get("from")
            )
            to_number = (
                getattr(call, "to", None)
                or getattr(call, "to_formatted", None)
                or getattr(call, "_properties", {}).get("to")
            )

            # ✅ Convert to IST
            start_time_utc = getattr(call, "start_time", None)
            start_time_ist = (
                start_time_utc.astimezone(ist).strftime("%Y-%m-%d %H:%M:%S %Z")
                if start_time_utc
                else None
            )

            call_data.append(
                {
                    "sid": call.sid,
                    "from": from_number,
                    "to": to_number,
                    "direction": getattr(call, "direction", None),
                    "status": getattr(call, "status", None),
                    "duration": getattr(call, "duration", None),
                    "start_time": start_time_ist,
                    "price": getattr(call, "price", None),
                    "price_unit": getattr(call, "price_unit", None),
                }
            )

        # ✅ Response for paginated vs export
        if limit is None:
            # CSV export
            return {"calls": call_data}

        # Paginated response
        return {
            "count": total_count,
            "limit": limit,
            "current_page": page,
            "calls": call_data,
        }


# ✅ Singleton instance
twilio_service = TwilioService()
