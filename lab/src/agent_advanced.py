from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from config import LabConfig, load_config
from memory_store import (
    CompactContext,
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
    facts_from_context,
    offline_response,
    scoped_thread_id,
)


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """An offline agent with recent messages, a compact summary, and a durable profile."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            # The prompt must keep the current user message in full.
            keep_messages=max(1, self.config.compact_keep_messages),
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self.thread_sessions: dict[str, set[str]] = {}
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(
            self.compact_memory.compaction_count(key) for key in self.thread_sessions.get(thread_id, ())
        )

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        self.profile_store.update_facts(user_id, extract_profile_updates(message))
        session_id = scoped_thread_id(user_id, thread_id)
        self.thread_sessions.setdefault(thread_id, set()).add(session_id)
        self.compact_memory.append(session_id, "user", message)
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        answer = self._offline_response(user_id, thread_id, message)
        self.compact_memory.append(session_id, "assistant", answer)
        self.thread_tokens[thread_id] = self.token_usage(thread_id) + estimate_tokens(message) + estimate_tokens(answer)
        self.thread_prompt_tokens[thread_id] = self.prompt_token_usage(thread_id) + prompt_tokens
        return {"response": answer, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        context = self._thread_context(user_id, thread_id)
        profile = self.profile_store.read_text(user_id)
        recent_tokens = sum(estimate_tokens(turn["content"]) for turn in context["messages"])
        return estimate_tokens(profile) + estimate_tokens(context["summary"]) + recent_tokens

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        context = self._thread_context(user_id, thread_id)
        profile = self.profile_store.read_text(user_id)
        facts = facts_from_context(context["messages"], context["summary"], profile)
        return offline_response(message, facts)

    def _thread_context(self, user_id: str, thread_id: str) -> CompactContext:
        return cast(CompactContext, self.compact_memory.context(scoped_thread_id(user_id, thread_id)))

    def _maybe_build_langchain_agent(self):
        """Reserved for the optional live provider."""
        return None
