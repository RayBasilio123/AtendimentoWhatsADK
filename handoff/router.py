import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from handoff.manager import handoff_manager
from gateway.evolution_client import EvolutionClient

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/handoffs", tags=["handoffs"])
evolution = EvolutionClient()


class ReplyBody(BaseModel):
    text: str


@router.get("/")
async def list_handoffs():
    """Lista todos os atendimentos humanos ativos."""
    return [s.to_dict() for s in handoff_manager.list_active()]


@router.get("/{phone}")
async def get_handoff(phone: str):
    """Retorna um atendimento específico pelo telefone."""
    s = handoff_manager.get(phone)
    if not s:
        raise HTTPException(status_code=404, detail="Atendimento não encontrado")
    return s.to_dict()


@router.post("/{phone}/reply")
async def reply_to_customer(phone: str, body: ReplyBody):
    """Envia resposta do atendente humano para o cliente via WhatsApp."""
    s = handoff_manager.get(phone)
    if not s:
        raise HTTPException(status_code=404, detail="Atendimento não encontrado")

    # Sessões internas do dashboard não têm número WhatsApp real
    if not phone.lstrip("+").isdigit():
        raise HTTPException(
            status_code=400,
            detail=f"'{phone}' não é um número WhatsApp válido. "
                   "Handoffs do chat interno não podem ser respondidos via WhatsApp."
        )

    handoff_manager.add_human_message(phone, body.text)
    try:
        await evolution.send_text(phone, body.text)
    except Exception as e:
        logger.error(f"Failed to send WhatsApp message to {phone}: {e}")
        raise HTTPException(status_code=502, detail=f"Erro ao enviar WhatsApp: {e}")

    logger.info(f"Human reply sent to {phone}: {body.text[:60]}")
    return {"status": "sent"}


@router.post("/{phone}/resolve")
async def resolve_handoff(phone: str):
    """Encerra o atendimento humano — próximas mensagens voltam para a IA."""
    s = handoff_manager.get(phone)
    if not s:
        raise HTTPException(status_code=404, detail="Atendimento não encontrado")

    handoff_manager.resolve(phone)
    logger.info(f"Handoff resolved for {phone}")
    return {"status": "resolved"}
