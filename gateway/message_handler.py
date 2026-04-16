import logging
from gateway.evolution_client import EvolutionClient
from a2a.client import A2AClient
from config.settings import A2A_ORCHESTRATOR_URL
from observability.tracer import observe, trace_context, set_span_input

logger = logging.getLogger(__name__)

evolution = EvolutionClient()
a2a_client = A2AClient(A2A_ORCHESTRATOR_URL)


@observe(name="whatsapp-message")
async def handle_incoming_message(message_data: dict):
    """Recebe mensagem do WhatsApp, verifica handoff ativo e roteia."""
    from handoff.manager import handoff_manager

    phone = message_data["phone"]
    text  = message_data["text"]
    name  = message_data.get("name", "")

    with trace_context(user_id=phone, session_id=phone, agent="gateway", metadata={"customer_name": name}):
        set_span_input(text)
        logger.info(f"New message from {phone} ({name}): {text}")

        if handoff_manager.is_active(phone):
            handoff_manager.add_customer_message(phone, text)
            logger.info(f"Message queued for human handoff — phone={phone}")
            await evolution.send_text(
                phone,
                "✅ Sua mensagem foi recebida pelo atendente. Responderemos em breve.",
            )
            return

        await evolution.send_typing(phone)

        try:
            response = await a2a_client.send_task(
                task={"message": text, "phone": phone, "name": name}
            )
            reply = response.get("reply", "Desculpe, não entendi. Pode repetir?")
            await evolution.send_text(phone, reply)

        except Exception as e:
            logger.error(f"Error processing message from {phone}: {e}")
            await evolution.send_text(
                phone,
                "Ocorreu um erro ao processar sua mensagem. Tente novamente em instantes.",
            )
