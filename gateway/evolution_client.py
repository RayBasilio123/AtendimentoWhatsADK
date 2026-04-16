import httpx
import logging
from config.settings import EVOLUTION_API_URL, EVOLUTION_API_KEY, EVOLUTION_INSTANCE

logger = logging.getLogger(__name__)


class EvolutionClient:
    def __init__(self):
        self.base_url = EVOLUTION_API_URL
        self.api_key = EVOLUTION_API_KEY
        self.instance = EVOLUTION_INSTANCE
        self.headers = {
            "apikey": self.api_key,
            "Content-Type": "application/json",
        }
        self._instance_token = None

    async def _get_instance_token(self) -> str:
        """Busca e cacheia o token da instância."""
        if self._instance_token:
            return self._instance_token

        async with httpx.AsyncClient() as client:
            # Tenta os dois endpoints possíveis da Evolution API (Go e Node)
            for endpoint in ("/instance/all", "/instance/fetchInstances"):
                try:
                    response = await client.get(
                        f"{self.base_url}{endpoint}", headers=self.headers, timeout=10
                    )
                    if not response.is_success:
                        continue
                    data = response.json()
                    items = data.get("data", data) if isinstance(data, dict) else data
                    if not isinstance(items, list):
                        continue
                    for inst in items:
                        name = inst.get("name") or inst.get("instance", {}).get("instanceName")
                        token = inst.get("token") or inst.get("instance", {}).get("apikey")
                        if name == self.instance and token:
                            self._instance_token = token
                            logger.info(f"Instance token loaded for {self.instance} via {endpoint}")
                            return self._instance_token
                except Exception as e:
                    logger.warning(f"Failed to fetch token from {endpoint}: {e}")

        # Fallback: usa a global API key diretamente para enviar
        logger.warning(f"Instance token not found — falling back to global API key")
        self._instance_token = self.api_key
        return self._instance_token

    async def send_text(self, phone: str, message: str) -> dict:
        token = await self._get_instance_token()
        url = f"{self.base_url}/send/text"
        payload = {"number": phone, "text": message}
        headers = {"apikey": token, "Content-Type": "application/json"}
        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code == 401:
                # Token expirado — limpa cache e tenta uma vez com token novo
                self._instance_token = None
                token = await self._get_instance_token()
                headers = {"apikey": token, "Content-Type": "application/json"}
                response = await client.post(url, json=payload, headers=headers)
            if not response.is_success:
                logger.error(f"sendText failed {response.status_code}: {response.text}")
            response.raise_for_status()
            logger.info(f"Message sent to {phone}")
            return response.json()

    async def send_typing(self, phone: str, duration: int = 3000) -> dict:
        return {}

    async def send_audio(self, phone: str, audio_url: str) -> dict:
        token = await self._get_instance_token()
        url = f"{self.base_url}/send/audio"
        payload = {"number": phone, "audio": audio_url}
        headers = {"apikey": token, "Content-Type": "application/json"}
        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            return response.json()

    async def get_instance_status(self) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{self.base_url}/instance/all", headers=self.headers)
            response.raise_for_status()
            for inst in response.json().get("data", []):
                if inst.get("name") == self.instance:
                    return inst
        return {}
