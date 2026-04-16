import logging
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from a2a.client import A2AClient
from config.settings import (
    GOOGLE_API_KEY,
    A2A_SALES_URL,
    A2A_SUPPORT_URL,
    A2A_FINANCIAL_URL,
)
from observability.tracer import observe, trace_context, set_span_input

logger = logging.getLogger(__name__)

session_service = InMemorySessionService()

sales_client = A2AClient(A2A_SALES_URL)
support_client = A2AClient(A2A_SUPPORT_URL)
financial_client = A2AClient(A2A_FINANCIAL_URL)

ORCHESTRATOR_INSTRUCTION = """
Você é um orquestrador inteligente de atendimento empresarial via WhatsApp.

Sua função é classificar a intenção do usuário e delegar para o agente correto:
- VENDAS: interesse em produtos, preços, promoções, compras
- SUPORTE: problemas técnicos, dúvidas sobre uso, reclamações
- FINANCEIRO: boletos, faturas, pagamentos, segunda via

Responda APENAS com uma das palavras: VENDAS, SUPORTE ou FINANCEIRO.
Se não conseguir classificar, responda: SUPORTE
"""

orchestrator_agent = LlmAgent(
    name="orchestrator",
    model="gemini-2.5-flash",
    instruction=ORCHESTRATOR_INSTRUCTION,
)

runner = Runner(
    agent=orchestrator_agent,
    app_name="poc-enterprise-orchestrator",
    session_service=session_service,
)

APP_NAME = "poc-enterprise-orchestrator"


@observe(name="orchestrator-classify")
async def classify_intent(message: str, session_id: str) -> str:
    """Usa o LLM para classificar a intenção da mensagem."""
    existing = await session_service.get_session(app_name=APP_NAME, user_id=session_id, session_id=session_id)
    if not existing:
        await session_service.create_session(app_name=APP_NAME, user_id=session_id, session_id=session_id)

    content = types.Content(
        role="user",
        parts=[types.Part(text=message)],
    )

    intent = "SUPORTE"
    async for event in runner.run_async(
        user_id=session_id,
        session_id=session_id,
        new_message=content,
    ):
        if event.is_final_response() and event.content:
            for part in event.content.parts:
                if part.text:
                    raw = part.text.strip().upper()
                    for keyword in ["VENDAS", "SUPORTE", "FINANCEIRO"]:
                        if keyword in raw:
                            intent = keyword
                            break

    logger.info(f"Intent classified for session {session_id}: {intent}")
    return intent


@observe(name="orchestrator-execute")
async def execute(message: str, phone: str, name: str, session_id: str) -> str:
    """Ponto de entrada do orquestrador: classifica e delega via A2A."""
    with trace_context(user_id=phone, session_id=session_id, agent="orchestrator", metadata={"customer_name": name}):
        set_span_input(message)

        intent = await classify_intent(message, session_id)

        task = {"message": message, "phone": phone, "name": name}

        if intent == "VENDAS":
            result = await sales_client.send_task(task, session_id)
        elif intent == "FINANCEIRO":
            result = await financial_client.send_task(task, session_id)
        else:
            result = await support_client.send_task(task, session_id)

    return result.get("reply", "Não consegui processar sua solicitação.")
