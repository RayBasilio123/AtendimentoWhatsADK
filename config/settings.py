import os
from dotenv import load_dotenv

load_dotenv()

# Evolution API
EVOLUTION_API_URL = os.getenv("EVOLUTION_API_URL", "http://localhost:8080")
EVOLUTION_API_KEY = os.getenv("EVOLUTION_API_KEY", "")
EVOLUTION_INSTANCE = os.getenv("EVOLUTION_INSTANCE", "poc-enterprise")

# Google ADK / Gemini
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "")

# A2A Agent URLs
A2A_ORCHESTRATOR_URL = os.getenv("A2A_ORCHESTRATOR_URL", "http://localhost:8001")
A2A_SALES_URL = os.getenv("A2A_SALES_URL", "http://localhost:8002")
A2A_SUPPORT_URL = os.getenv("A2A_SUPPORT_URL", "http://localhost:8003")
A2A_FINANCIAL_URL = os.getenv("A2A_FINANCIAL_URL", "http://localhost:8004")

# App
WEBHOOK_PORT = int(os.getenv("WEBHOOK_PORT", "8000"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
