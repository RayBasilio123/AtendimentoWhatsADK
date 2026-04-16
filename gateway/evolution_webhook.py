import logging
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from typing import Optional

logger = logging.getLogger(__name__)

router = APIRouter()


class WebhookMessage(BaseModel):
    event: str
    instance: str
    data: dict


def extract_message(payload: dict) -> Optional[dict]:
    """Extrai dados relevantes da mensagem recebida da Evolution API."""
    try:
        data = payload.get("data", {})
        event = payload.get("event", "")

        # Evolution Go format
        if event == "Message":
            info = data.get("Info", {})
            if info.get("IsFromMe", False):
                return None

            # Ignora mensagens de grupos
            if info.get("IsGroup", False):
                return None
            if "@g.us" in info.get("Chat", ""):
                return None

            message = data.get("Message", {})
            text = (
                message.get("conversation")
                or message.get("extendedTextMessage", {}).get("text")
                or message.get("imageMessage", {}).get("caption")
                or ""
            )
            phone = info.get("Sender", "").replace("@s.whatsapp.net", "")
            return {
                "phone": phone,
                "name": info.get("PushName", ""),
                "text": text.strip(),
                "message_id": info.get("ID", ""),
            }

        # Evolution API Node.js format
        key = data.get("key", {})
        message = data.get("message", {})
        if key.get("fromMe", False):
            return None
        text = (
            message.get("conversation")
            or message.get("extendedTextMessage", {}).get("text")
            or message.get("imageMessage", {}).get("caption")
            or ""
        )
        phone = key.get("remoteJid", "").replace("@s.whatsapp.net", "")
        return {
            "phone": phone,
            "name": data.get("pushName", ""),
            "text": text.strip(),
            "message_id": key.get("id", ""),
        }
    except Exception as e:
        logger.error(f"Error extracting message: {e}")
        return None


@router.post("/webhook/evolution")
async def evolution_webhook(request: Request):
    from gateway.message_handler import handle_incoming_message

    try:
        payload = await request.json()
        event = payload.get("event", "")

        logger.info(f"Webhook received: event={event}")

        if event not in ("messages.upsert", "Message"):
            return {"status": "ignored", "event": event}

        message_data = extract_message(payload)

        if not message_data or not message_data.get("text"):
            return {"status": "ignored", "reason": "empty or outgoing message"}

        await handle_incoming_message(message_data)

        return {"status": "ok"}

    except Exception as e:
        logger.error(f"Webhook error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
