import logging
from typing import Optional, Dict, Any
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

class SMSService:
    def __init__(self):
        self.provider = settings.SMS_PROVIDER.lower()
        self.api_key = settings.SMS_API_KEY
        self.sender = settings.SMS_SENDER
        self.account_sid = settings.TWILIO_ACCOUNT_SID
        self.auth_token = settings.TWILIO_AUTH_TOKEN

    async def send_sms(self, to_phone: str, message: str) -> Dict[str, Any]:
        """
        Sends SMS to recipient phone number using configured provider.
        Does not raise exceptions to ensure caller stability.
        Returns result payload with success status.
        """
        if not to_phone:
            logger.warning("SMS dispatch skipped: No recipient phone number provided.")
            return {"success": False, "error": "No recipient phone number"}

        logger.info(f"Dispatching SMS to {to_phone} via provider '{self.provider}'")

        try:
            if self.provider == "twilio" and self.account_sid and self.auth_token:
                return await self._send_twilio_sms(to_phone, message)
            elif self.provider in ("console", "dummy"):
                logger.info(f"[SMS MOCK TO {to_phone}]: {message}")
                return {"success": True, "provider": self.provider, "message": "Simulated SMS sent"}
            else:
                # Default fallback mock mode
                logger.info(f"[SMS FALLBACK MOCK TO {to_phone}]: {message}")
                return {"success": True, "provider": "dummy_fallback", "message": "Simulated SMS sent"}
        except Exception as e:
            logger.error(f"Failed to send SMS to {to_phone}: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    async def _send_twilio_sms(self, to_phone: str, message: str) -> Dict[str, Any]:
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json"
        data = {
            "From": self.sender,
            "To": to_phone,
            "Body": message
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                url,
                data=data,
                auth=(self.account_sid, self.auth_token)
            )
            if resp.status_code in (200, 201):
                logger.info(f"Twilio SMS sent successfully to {to_phone}")
                return {"success": True, "provider": "twilio", "response": resp.json()}
            else:
                logger.error(f"Twilio SMS API error {resp.status_code}: {resp.text}")
                return {"success": False, "provider": "twilio", "error": resp.text}

sms_service = SMSService()
