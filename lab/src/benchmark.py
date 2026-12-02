from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

from tabulate import tabulate

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _matched_count(answer: str, expected: list[str]) -> int:
    normalized = _normalize(answer)
    return sum(_normalize(fact) in normalized for fact in expected)


def recall_points(answer: str, expected: list[str]) -> float:
    matched = _matched_count(answer, expected)
    if not matched:
        return 0.0
    return 1.0 if matched == len(expected) else 0.5


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Award four points for coverage and one for a concise matching answer."""
    matched = _matched_count(answer, expected)
    if not matched:
        return 0.0
    return 4 * matched / len(expected) + float(len(answer.split()) <= 60)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    users = {conversation["user_id"] for conversation in conversations}
    initial_bytes = sum(agent.memory_file_size(user) for user in users)
    threads = []
    recall_scores = []
    quality_scores = []

    for index, conversation in enumerate(conversations):
        user_id = conversation["user_id"]
        training_thread = f"{index}:training"
        threads.append(training_thread)
        for message in conversation["turns"]:
            agent.reply(user_id, training_thread, message)

        for question_index, item in enumerate(conversation["recall_questions"]):
            recall_thread = f"{index}:recall:{question_index}"
            threads.append(recall_thread)
            answer = agent.reply(user_id, recall_thread, item["question"])["response"]
            expected = item["expected_contains"]
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(thread) for thread in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(thread) for thread in threads),
        recall_score=mean(recall_scores) if recall_scores else 0.0,
        response_quality=mean(quality_scores) if quality_scores else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(user) for user in users) - initial_bytes,
        compactions=sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    headers = (
        "Agent", "Agent tokens only", "Prompt tokens processed", "Cross-session recall",
        "Response quality", "Memory growth (bytes)", "Compactions",
    )
    cells = [
        (row.agent_name, row.agent_tokens_only, row.prompt_tokens_processed, row.recall_score,
         row.response_quality, row.memory_growth_bytes, row.compactions)
        for row in rows
    ]
    return tabulate(cells, headers=headers, tablefmt="github", floatfmt=".3f")


def main() -> None:
    config = load_config(Path(__file__).resolve().parents[2])
    suites = (
        ("Standard benchmark", "conversations.json"),
        ("Long-Context Stress benchmark", "advanced_long_context.json"),
    )
    for index, (title, filename) in enumerate(suites):
        conversations = load_conversations(config.data_dir / filename)
        with TemporaryDirectory(prefix="day18-memory-") as state_dir:
            baseline_config = replace(config, state_dir=Path(state_dir) / "baseline", live_mode=False)
            advanced_config = replace(config, state_dir=Path(state_dir) / "advanced", live_mode=False)
            rows = [
                run_agent_benchmark("Baseline", BaselineAgent(baseline_config, force_offline=True), conversations,
                                    baseline_config),
                run_agent_benchmark("Advanced", AdvancedAgent(advanced_config, force_offline=True), conversations,
                                    advanced_config),
            ]
        if index:
            print()
        print(f"## {title}\n")
        print(format_rows(rows))


if __name__ == "__main__":
    main()
