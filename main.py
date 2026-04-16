import asyncio
import logging
from pathlib import Path
import uvicorn
from fastapi import FastAPI
from contextlib import asynccontextmanager

from config.settings import WEBHOOK_PORT, LOG_LEVEL
from gateway.evolution_webhook import router as webhook_router
from a2a.server import create_a2a_router
from handoff.router import router as handoff_router

import agents.orchestrator.agent as orchestrator
import agents.sales.agent as sales
import agents.support.agent as support
import agents.financial.agent as financial

_log_dir = Path(__file__).parent / "logs"
_log_dir.mkdir(exist_ok=True)

_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
_file_handler = logging.FileHandler(_log_dir / "app.log", encoding="utf-8")
_file_handler.setFormatter(_fmt)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(), _file_handler],
)
logger = logging.getLogger(__name__)


def create_agent_app(agent_module, prefix: str, port: int) -> tuple:
    """Cria um app FastAPI para um agente A2A."""
    app = FastAPI(title=f"Agent {prefix}")
    router = create_a2a_router(agent_module.execute)
    app.include_router(router, prefix=f"/{prefix}")
    return app, port


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("POC Enterprise starting up...")
    yield
    logger.info("POC Enterprise shutting down...")
    from observability.tracer import flush
    flush()


# App principal (webhook + health)
main_app = FastAPI(title="POC Enterprise - WhatsApp Multi-Agent", lifespan=lifespan)
main_app.include_router(webhook_router)
main_app.include_router(handoff_router)


@main_app.get("/health")
async def health():
    return {"status": "ok", "service": "poc-enterprise"}


@main_app.get("/")
async def root():
    return {
        "name": "POC Enterprise Multi-Agent",
        "agents": ["orchestrator", "sales", "support", "financial"],
        "protocol": "A2A + Google ADK",
    }


# Apps dos agentes A2A
orchestrator_app = FastAPI(title="Orchestrator Agent")
orchestrator_app.include_router(create_a2a_router(orchestrator.execute))

sales_app = FastAPI(title="Sales Agent")
sales_app.include_router(create_a2a_router(sales.execute))

support_app = FastAPI(title="Support Agent")
support_app.include_router(create_a2a_router(support.execute))

financial_app = FastAPI(title="Financial Agent")
financial_app.include_router(create_a2a_router(financial.execute))


async def run_server(app: FastAPI, port: int, name: str):
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info")
    server = uvicorn.Server(config)
    logger.info(f"{name} running on port {port}")
    await server.serve()


async def main():
    await asyncio.gather(
        run_server(main_app, WEBHOOK_PORT, "Gateway/Webhook"),
        run_server(orchestrator_app, 8001, "Orchestrator Agent"),
        run_server(sales_app, 8002, "Sales Agent"),
        run_server(support_app, 8003, "Support Agent"),
        run_server(financial_app, 8004, "Financial Agent"),
    )


if __name__ == "__main__":
    asyncio.run(main())
