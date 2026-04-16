import logging
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types
from observability.tracer import observe, trace_context, set_span_input, score_handoff

logger = logging.getLogger(__name__)

session_service = InMemorySessionService()
APP_NAME = "poc-enterprise-sales"

# Lista mutável — sobrevive ao copy_context() interno do ADK Runner
_handoff_pending: list = []

PRODUCT_CATALOG = [
    {"id": "P001", "name": "Plano Básico",        "price": 99.90,  "description": "Até 5 usuários, suporte por email"},
    {"id": "P002", "name": "Plano Profissional",   "price": 299.90, "description": "Até 20 usuários, suporte prioritário"},
    {"id": "P003", "name": "Plano Enterprise",     "price": 999.90, "description": "Usuários ilimitados, suporte 24/7, SLA garantido"},
]


def list_products() -> str:
    """Lista os produtos/planos disponíveis."""
    lines = ["*Nossos planos disponíveis:*\n"]
    for p in PRODUCT_CATALOG:
        lines.append(f"• *{p['name']}* — R$ {p['price']:.2f}\n  _{p['description']}_")
    return "\n".join(lines)


def get_product_details(product_id: str) -> str:
    """Retorna detalhes de um produto específico pelo ID."""
    for p in PRODUCT_CATALOG:
        if p["id"].upper() == product_id.upper():
            return (
                f"*{p['name']}*\n"
                f"Preço: R$ {p['price']:.2f}/mês\n"
                f"Descrição: {p['description']}\n\n"
                f"Para contratar, acesse: https://empresa.com/planos/{p['id'].lower()}"
            )
    return "Produto não encontrado. Use list_products para ver os planos disponíveis."


def register_lead(phone: str, name: str, product_id: str) -> str:
    """Registra um lead interessado em um produto."""
    logger.info(f"Lead registered: {name} ({phone}) interested in {product_id}")
    return f"Ótimo! Registrei seu interesse no plano. Um consultor entrará em contato com {name} em breve."


def request_handoff(reason: str, summary: str) -> str:
    """
    Transfere o cliente para um atendente humano especializado.
    Use quando o cliente estiver pronto para fechar contrato ou pedir condições especiais.
    Forneça um resumo detalhado para o atendente humano.
    """
    logger.warning(f"[HANDOFF] sales tool called — reason: {reason[:80]}")
    _handoff_pending.append({"reason": reason, "summary": summary})
    return (
        "Perfeito! Vou te conectar agora com um de nossos consultores de vendas "
        "para finalizar sua contratação. Por favor, aguarde um momento. 😊"
    )


list_tool     = FunctionTool(list_products)
details_tool  = FunctionTool(get_product_details)
lead_tool     = FunctionTool(register_lead)
handoff_tool  = FunctionTool(request_handoff)

SALES_INSTRUCTION = """
Você é um consultor de vendas especializado e empático.
Seu objetivo é entender a necessidade do cliente e apresentar o plano mais adequado.

Você tem acesso a:
- list_products: lista todos os planos disponíveis
- get_product_details: detalhes de um plano específico
- register_lead: registra o interesse do cliente
- request_handoff: transfere para atendente humano

Fluxo:
1. Pergunte sobre a necessidade/tamanho da empresa se não souber
2. Apresente o plano mais adequado com get_product_details
3. Se o cliente confirmar que quer contratar, pedir condições especiais,
   negociar preço ou assinar contrato → use request_handoff imediatamente.
   No parâmetro `summary` inclua: nome do cliente, telefone, plano de interesse,
   necessidades mencionadas e ponto exato da conversa em que ele decidiu.
4. Seja consultivo, não pressione

Responda sempre em português brasileiro.
"""

sales_agent = LlmAgent(
    name="sales_agent",
    model="gemini-2.5-flash",
    instruction=SALES_INSTRUCTION,
    tools=[list_tool, details_tool, lead_tool, handoff_tool],
)

runner = Runner(
    agent=sales_agent,
    app_name=APP_NAME,
    session_service=session_service,
)


@observe(name="sales-execute")
async def execute(message: str, phone: str, name: str, session_id: str) -> str:
    """Processa mensagem de vendas e detecta solicitação de handoff."""
    _handoff_pending.clear()

    with trace_context(user_id=phone, session_id=session_id, agent="sales", metadata={"customer_name": name}):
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

        _transfer_keywords = ("atendente", "consultor", "transferindo", "transferir", "aguarde")
        if not handoff and reply and any(k in reply.lower() for k in _transfer_keywords):
            logger.warning(f"[HANDOFF] sales fallback triggered for {phone}")
            handoff = {"reason": "Transferência detectada na resposta do agente", "summary": reply}

        if handoff and phone.lstrip("+").isdigit():
            from handoff.manager import handoff_manager
            handoff_manager.create(
                phone=phone, name=name, agent_origin="sales",
                reason=handoff["reason"], summary=handoff["summary"],
            )
            score_handoff(phone=phone, agent="sales")
            logger.warning(f"[HANDOFF] created for {phone} (sales)")

    return reply or "Posso te ajudar com informações sobre nossos planos!"
