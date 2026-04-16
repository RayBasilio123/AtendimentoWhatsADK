import httpx
import uuid
import logging

logger = logging.getLogger(__name__)


class A2AClient:
    """Cliente A2A para comunicação entre agentes."""

    def __init__(self, agent_url: str):
        self.agent_url = agent_url.rstrip("/")

    async def send_task(self, task: dict, session_id: str = None) -> dict:
        """Envia uma tarefa para um agente via protocolo A2A."""
        task_id = str(uuid.uuid4())
        session_id = session_id or task.get("phone", str(uuid.uuid4()))

        payload = {
            "jsonrpc": "2.0",
            "id": task_id,
            "method": "tasks/send",
            "params": {
                "id": task_id,
                "sessionId": session_id,
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": task.get("message", "")}],
                },
                "metadata": {
                    "phone": task.get("phone", ""),
                    "name": task.get("name", ""),
                },
            },
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{self.agent_url}",
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            result = response.json()

        return self._extract_reply(result)

    def _extract_reply(self, result: dict) -> dict:
        """Extrai a resposta textual do resultado A2A."""
        try:
            parts = (
                result.get("result", {})
                .get("status", {})
                .get("message", {})
                .get("parts", [])
            )
            text = " ".join(p.get("text", "") for p in parts if p.get("type") == "text")
            return {"reply": text or "Sem resposta do agente."}
        except Exception as e:
            logger.error(f"Error extracting reply: {e}")
            return {"reply": "Erro ao processar resposta."}
