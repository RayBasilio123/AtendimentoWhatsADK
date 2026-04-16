import logging
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types
from observability.tracer import observe, trace_context, set_span_input, score_handoff

logger = logging.getLogger(__name__)

session_service = InMemorySessionService()
APP_NAME = "poc-enterprise-support"

_handoff_pending: list = []

FAQ_DATABASE = {
    "horário":      "Nosso horário de atendimento é de segunda a sexta, das 8h às 18h.",
    "prazo":        "O prazo de entrega padrão é de 3 a 5 dias úteis.",
    "cancelamento": "Para cancelar um pedido, entre em contato em até 24h após a compra.",
    "troca":        "Trocas e devoluções são aceitas em até 7 dias corridos após o recebimento.",
    "garantia":     "Todos os produtos possuem garantia mínima de 12 meses.",
}


def search_faq(question: str) -> str:
    """Busca resposta na base de conhecimento de FAQ."""
    q = question.lower()
    for keyword, answer in FAQ_DATABASE.items():
        if keyword in q:
            return answer
    return "Não encontrei uma resposta específica para isso na base de conhecimento."


def open_ticket(phone: str, description: str) -> str:
    """Abre um chamado de suporte para o cliente."""
    ticket_id = f"TKT-{phone[-4:]}-{hash(description) % 10000:04d}"
    logger.info(f"Ticket opened: {ticket_id} for {phone}")
    return (
        f"Chamado aberto com sucesso!\n"
        f"Protocolo: *{ticket_id}*\n"
        f"Retornaremos em até 24 horas."
    )


def request_handoff(reason: str, summary: str) -> str:
    """
    Transfere o cliente para um atendente humano.
    Use quando: FAQ não resolveu, cliente está insatisfeito, problema técnico complexo,
    ou cliente pede explicitamente falar com humano.
    Forneça um resumo detalhado para o atendente.
    """
    logger.warning(f"[HANDOFF] support tool called — reason: {reason[:80]}")
    _handoff_pending.append({"reason": reason, "summary": summary})
    return (
        "Entendido! Vou transferir você agora para um de nossos atendentes especializados. "
        "Eles já terão todo o histórico da nossa conversa. Aguarde um momento. 🙏"
    )


faq_tool     = FunctionTool(search_faq)
ticket_tool  = FunctionTool(open_ticket)
handoff_tool = FunctionTool(request_handoff)

SUPPORT_INSTRUCTION = """
Você é um agente de suporte ao cliente de uma empresa.
Seja cordial, objetivo e empático.

Você tem acesso a:
- search_faq: busca respostas na base de conhecimento
- open_ticket: abre um chamado de suporte
- request_handoff: transfere para atendente humano

Fluxo:
1. Tente responder com search_faq primeiro
2. Se não resolver, abra um chamado com open_ticket
3. Use request_handoff quando:
   - O problema é técnico complexo e exige análise humana
   - O cliente expressa frustração forte ou insatisfação
   - O cliente pede explicitamente falar com uma pessoa
   - Após abrir ticket, o cliente insiste que precisa de ajuda imediata
   No parâmetro `summary` inclua: nome, telefone, problema detalhado,
   o que já foi tentado e o estado emocional do cliente.
4. Sempre confirme se o cliente ficou satisfeito

Responda sempre em português brasileiro.
"""

support_agent = LlmAgent(
    name="support_agent",
    model="gemini-2.5-flash",
    instruction=SUPPORT_INSTRUCTION,
    tools=[faq_tool, ticket_tool, handoff_tool],
)

runner = Runner(
    agent=support_agent,
    app_name=APP_NAME,
    session_service=session_service,
)


@observe(name="support-execute")
async def execute(message: str, phone: str, name: str, session_id: str) -> str:
    """Processa mensagem de suporte e detecta solicitação de handoff."""
    _handoff_pending.clear()

    with trace_context(user_id=phone, session_id=session_id, agent="support", metadata={"customer_name": name}):
        set_span_input(message)

        full_message = f"[Cliente: {name} | Tel: {phone}]\n{message}"

        existing = await session_service.get_session(
            app_name=APP_NAME, user_id=session_id, session_id=session_id
        )
        if not existing:
            await session_service.create_session(
                app_name=APP_NAME, user_id=session_id, session_id=session_id
            )

        content = types.Content(role="user", parts=[types.Part(text=full_message)])

        reply = ""
        async for event in runner.run_async(
            user_id=session_id, session_id=session_id, new_message=content
        ):
            if event.is_final_response() and event.content:
                for part in event.content.parts:
                    if part.text:
                        reply += part.text

        handoff = _handoff_pending[0] if _handoff_pending else None

        _transfer_keywords = ("atendente", "especialista", "transferindo", "transferir", "aguarde")
        if not handoff and reply and any(k in reply.lower() for k in _transfer_keywords):
            logger.warning(f"[HANDOFF] support fallback triggered for {phone}")
            handoff = {"reason": "Transferência detectada na resposta do agente", "summary": reply}

        if handoff and phone.lstrip("+").isdigit():
            from handoff.manager import handoff_manager
            handoff_manager.create(
                phone=phone, name=name, agent_origin="support",
                reason=handoff["reason"], summary=handoff["summary"],
            )
            score_handoff(phone=phone, agent="support")
            logger.warning(f"[HANDOFF] created for {phone} (support)")

    return reply or "Nosso time de suporte entrará em contato em breve."
