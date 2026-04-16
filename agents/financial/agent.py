import logging
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types
from observability.tracer import observe, trace_context, set_span_input, score_handoff

logger = logging.getLogger(__name__)

session_service = InMemorySessionService()
APP_NAME = "poc-enterprise-financial"

_handoff_pending: list = []

INVOICES_DB = {
    "11999990001": {"status": "pendente", "value": 299.90,  "due_date": "2026-04-20", "barcode": "23793.38128 60007.827136 95000.063305 1 10010000029990"},
    "11999990002": {"status": "pago",     "value": 99.90,   "due_date": "2026-03-15", "barcode": None},
    "11999990003": {"status": "vencido",  "value": 999.90,  "due_date": "2026-03-01", "barcode": "23793.38128 60007.827136 95000.063306 2 10010000099990"},
}


def get_invoice_status(phone: str) -> str:
    """Consulta o status da fatura do cliente pelo número de telefone."""
    invoice = INVOICES_DB.get(phone)
    if not invoice:
        return "Não encontrei faturas associadas a este número."

    icon = {"pendente": "⏳", "pago": "✅", "vencido": "🔴"}.get(invoice["status"], "❓")
    return (
        f"{icon} *Fatura:* {invoice['status'].upper()}\n"
        f"💰 *Valor:* R$ {invoice['value']:.2f}\n"
        f"📅 *Vencimento:* {invoice['due_date']}"
    )


def get_invoice_barcode(phone: str) -> str:
    """Envia o código de barras/linha digitável da fatura em aberto."""
    invoice = INVOICES_DB.get(phone)
    if not invoice:
        return "Não encontrei faturas para este número."
    if invoice["status"] == "pago":
        return "Sua fatura já está paga. Não há boleto em aberto."
    if not invoice.get("barcode"):
        return "O boleto para esta fatura não está disponível no momento."
    return (
        f"*Linha digitável do seu boleto:*\n\n"
        f"`{invoice['barcode']}`\n\n"
        f"Vencimento: {invoice['due_date']}\n"
        f"Valor: R$ {invoice['value']:.2f}\n\n"
        f"_Copie o código acima para pagar no seu banco._"
    )


def request_handoff(reason: str, summary: str) -> str:
    """
    Transfere o cliente para o setor financeiro humano.
    Use quando: fatura vencida precisa de negociação, disputa de cobrança,
    cliente contesta valor, ou solicita parcelamento/desconto.
    Forneça um resumo detalhado do caso para o atendente.
    """
    logger.warning(f"[HANDOFF] financial tool called — reason: {reason[:80]}")
    _handoff_pending.append({"reason": reason, "summary": summary})
    return (
        "Vou encaminhar seu caso para nossa equipe financeira agora. "
        "Eles já terão todas as informações da sua situação e poderão te ajudar "
        "com negociação ou esclarecimentos. Aguarde um instante. 💼"
    )


status_tool  = FunctionTool(get_invoice_status)
barcode_tool = FunctionTool(get_invoice_barcode)
handoff_tool = FunctionTool(request_handoff)

FINANCIAL_INSTRUCTION = """
Você é um assistente financeiro de uma empresa.
Ajude o cliente com consultas de faturas, boletos e pagamentos.

Você tem acesso a:
- get_invoice_status: verifica status da fatura pelo telefone do cliente
- get_invoice_barcode: envia a linha digitável do boleto
- request_handoff: transfere para a equipe financeira humana

Fluxo:
1. Consulte o status com get_invoice_status primeiro
2. Se o cliente precisar do boleto, use get_invoice_barcode
3. Use request_handoff quando:
   - A fatura está vencida e o cliente quer negociar prazo ou desconto
   - O cliente contesta o valor cobrado
   - O cliente solicita parcelamento
   - O cliente pede falar com alguém do financeiro
   No parâmetro `summary` inclua: nome, telefone, status da fatura,
   valor, motivo detalhado do contato e o que o cliente está pedindo.

Use o telefone disponível nos metadados para consultar as faturas.
Responda sempre em português brasileiro.
"""

financial_agent = LlmAgent(
    name="financial_agent",
    model="gemini-2.5-flash",
    instruction=FINANCIAL_INSTRUCTION,
    tools=[status_tool, barcode_tool, handoff_tool],
)

runner = Runner(
    agent=financial_agent,
    app_name=APP_NAME,
    session_service=session_service,
)


@observe(name="financial-execute")
async def execute(message: str, phone: str, name: str, session_id: str) -> str:
    """Processa mensagem financeira e detecta solicitação de handoff."""
    _handoff_pending.clear()

    with trace_context(user_id=phone, session_id=session_id, agent="financial", metadata={"customer_name": name}):
        set_span_input(message)

        full_message = (
            f"[Cliente: {name} | Tel: {phone}]\n{message}\n\n"
            f"[Use o telefone {phone} para consultar as faturas]"
        )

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

        _transfer_keywords = ("atendente", "equipe financeira", "transferindo", "transferir", "aguarde")
        if not handoff and reply and any(k in reply.lower() for k in _transfer_keywords):
            logger.warning(f"[HANDOFF] financial fallback triggered for {phone}")
            handoff = {"reason": "Transferência detectada na resposta do agente", "summary": reply}

        if handoff and phone.lstrip("+").isdigit():
            from handoff.manager import handoff_manager
            handoff_manager.create(
                phone=phone, name=name, agent_origin="financial",
                reason=handoff["reason"], summary=handoff["summary"],
            )
            score_handoff(phone=phone, agent="financial")
            logger.warning(f"[HANDOFF] created for {phone} (financial)")

    return reply or "Nosso time financeiro entrará em contato em breve."
