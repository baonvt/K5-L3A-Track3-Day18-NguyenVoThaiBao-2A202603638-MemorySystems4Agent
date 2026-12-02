from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import estimate_tokens, facts_from_context, offline_response, scoped_thread_id


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """A deterministic agent with only in-memory conversation history."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self.thread_sessions: dict[str, set[str]] = {}
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        session_id = scoped_thread_id(user_id, thread_id)
        self.thread_sessions.setdefault(thread_id, set()).add(session_id)
        return self._reply_offline(session_id, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.sessions[key].token_usage for key in self.thread_sessions.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(
            self.sessions[key].prompt_tokens_processed for key in self.thread_sessions.get(thread_id, ())
        )

    def compaction_count(self, thread_id: str) -> int:
        return 0

    def memory_file_size(self, user_id: str) -> int:
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.append({"role": "user", "content": message})
        prompt_tokens = sum(estimate_tokens(turn["content"]) for turn in session.messages)
        answer = offline_response(message, facts_from_context(session.messages))
        session.messages.append({"role": "assistant", "content": answer})
        session.token_usage += estimate_tokens(message) + estimate_tokens(answer)
        session.prompt_tokens_processed += prompt_tokens
        return {"response": answer, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _maybe_build_langchain_agent(self):
        """Reserved for the optional live provider."""
        return None
