from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class HandoffSession:
    phone: str
    name: str
    agent_origin: str   # "sales" | "support" | "financial"
    reason: str
    summary: str
    messages: list = field(default_factory=list)  # [{"role", "content", "timestamp"}]
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    status: str = "waiting"  # waiting | active | resolved

    def unread_count(self) -> int:
        count = 0
        for msg in reversed(self.messages):
            if msg["role"] == "human":
                break
            if msg["role"] == "customer":
                count += 1
        return count

    def to_dict(self) -> dict:
        return {
            "phone": self.phone,
            "name": self.name,
            "agent_origin": self.agent_origin,
            "reason": self.reason,
            "summary": self.summary,
            "messages": self.messages,
            "created_at": self.created_at,
            "status": self.status,
            "unread": self.unread_count(),
        }


class HandoffManager:
    def __init__(self):
        self._sessions: dict[str, HandoffSession] = {}

    def create(
        self,
        phone: str,
        name: str,
        agent_origin: str,
        reason: str,
        summary: str,
    ) -> HandoffSession:
        session = HandoffSession(
            phone=phone,
            name=name,
            agent_origin=agent_origin,
            reason=reason,
            summary=summary,
        )
        self._sessions[phone] = session
        return session

    def is_active(self, phone: str) -> bool:
        s = self._sessions.get(phone)
        return s is not None and s.status != "resolved"

    def get(self, phone: str) -> Optional[HandoffSession]:
        return self._sessions.get(phone)

    def add_customer_message(self, phone: str, text: str):
        s = self._sessions.get(phone)
        if s:
            s.messages.append(
                {"role": "customer", "content": text, "timestamp": datetime.now().isoformat()}
            )
            if s.status == "waiting":
                s.status = "active"

    def add_human_message(self, phone: str, text: str):
        s = self._sessions.get(phone)
        if s:
            s.messages.append(
                {"role": "human", "content": text, "timestamp": datetime.now().isoformat()}
            )

    def resolve(self, phone: str):
        s = self._sessions.get(phone)
        if s:
            s.status = "resolved"

    def list_active(self) -> list[HandoffSession]:
        return [s for s in self._sessions.values() if s.status != "resolved"]


# Singleton compartilhado por toda a aplicação
handoff_manager = HandoffManager()
