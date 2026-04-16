import logging
from fastapi import APIRouter, Request, HTTPException

logger = logging.getLogger(__name__)


def create_a2a_router(agent_executor) -> APIRouter:
    """
    Cria um router FastAPI compatível com o protocolo A2A.
    agent_executor: função async que recebe (message, phone, name) e retorna str
    """
    router = APIRouter()

    @router.post("/")
    async def a2a_endpoint(request: Request):
        try:
            body = await request.json()
            method = body.get("method", "")
            params = body.get("params", {})
            task_id = body.get("id", "unknown")

            if method != "tasks/send":
                raise HTTPException(status_code=400, detail=f"Method not supported: {method}")

            message_parts = params.get("message", {}).get("parts", [])
            message_text = " ".join(
                p.get("text", "") for p in message_parts if p.get("type") == "text"
            )
            metadata = params.get("metadata", {})
            phone = metadata.get("phone", "")
            name = metadata.get("name", "")
            session_id = params.get("sessionId", phone)

            logger.info(f"A2A task received: session={session_id}, message={message_text[:80]}")

            reply = await agent_executor(
                message=message_text,
                phone=phone,
                name=name,
                session_id=session_id,
            )

            return {
                "jsonrpc": "2.0",
                "id": task_id,
                "result": {
                    "id": task_id,
                    "sessionId": session_id,
                    "status": {
                        "state": "completed",
                        "message": {
                            "role": "agent",
                            "parts": [{"type": "text", "text": reply}],
                        },
                    },
                },
            }

        except Exception as e:
            logger.error(f"A2A server error: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    return router
