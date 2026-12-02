from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import LabConfig, load_config
from memory_store import CompactMemoryManager, UserProfileStore, estimate_tokens


def make_config(tmp_path: Path) -> LabConfig:
    return replace(
        load_config(tmp_path),
        state_dir=tmp_path / "student-state",
        compact_threshold_tokens=72,
        compact_keep_messages=2,
        live_mode=False,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("mai") == ""
    assert store.file_size("mai") == 0
    path = store.write_text("mai", "# Hồ sơ\nHuế và Huế\n")
    other_path = store.write_text("Mai", "Đồng Nai")
    assert path.name == "User.md"
    assert path != other_path
    assert path.is_relative_to(store.root_dir.resolve())

    assert store.edit_text("mai", "Huế", "Vĩnh Long")
    assert not store.edit_text("mai", "không tìm thấy", "Bạc Liêu")
    expected = "# Hồ sơ\nVĩnh Long và Huế\n"
    restarted = UserProfileStore(store.root_dir)
    assert restarted.read_text("mai") == expected
    assert restarted.file_size("mai") == len(expected.encode("utf-8"))
    assert restarted.read_text("Mai") == "Đồng Nai"
    with pytest.raises(ValueError):
        store.path_for(r"..\outside")


def test_compact_trigger(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    memory = CompactMemoryManager(config.compact_threshold_tokens, config.compact_keep_messages)
    memory.append("long", "user", "Mình tên là Bảo Trân.")
    for index in range(6):
        memory.append("long", "user", f"Ghi chú {index}. " + "Bối cảnh về mô hình dữ liệu. " * 20)
    memory.append("long", "user", "Lượt áp chót.")
    memory.append("long", "assistant", "Lượt mới nhất.")
    memory.append("other", "user", "Luồng riêng.")

    context = memory.context("long")
    assert "Bảo Trân" in context["summary"]
    assert context["compactions"] == memory.compaction_count("long") >= 2
    assert context["messages"] == [
        {"role": "user", "content": "Lượt áp chót."},
        {"role": "assistant", "content": "Lượt mới nhất."},
    ]
    assert memory.context("other") == {
        "messages": [{"role": "user", "content": "Luồng riêng."}],
        "summary": "",
        "compactions": 0,
    }


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    user = "user_1"
    intro = "Tôi tên là Yến Nhi. Tôi đang sinh sống tại Montréal. Tôi làm nha sĩ."
    question = "Tên tôi và nơi tôi đang sống là gì? Tôi đang làm nghề gì?"
    for agent in (baseline, advanced):
        agent.reply(user, "intro", intro)

    known = baseline.reply(user, "intro", question)["response"]
    assert "Yến Nhi" in known and "Montréal" in known and "nha sĩ" in known
    assert "Yến Nhi" not in baseline.reply(user, "fresh", question)["response"]
    assert "Yến Nhi" not in baseline.reply("other", "intro", question)["response"]

    advanced.reply(user, "intro", "Đính chính: trước đây tôi sống ở Montréal, nay tôi chuyển sang sống ở Helsinki.")
    advanced.reply(user, "intro", "Tôi từng làm nha sĩ, nay tôi chuyển sang làm kiến trúc sư.")
    advanced.reply(user, "intro", "Reykjavik chỉ là nơi tôi đi họp.")
    advanced.reply(user, "intro", "Tôi có ở Montréal không?")
    advanced.reply(user, "intro", "Tôi chỉ nói đùa thôi, tôi là Tổng Giám Đốc.")
    advanced.reply(user, "intro", "Nếu ở Viên, tôi đang làm phi công.")
    advanced.reply("other", "intro", "Tôi tên là Thanh Lam. Tôi đang sống ở Đà Lạt.")

    restarted = AdvancedAgent(config, force_offline=True)
    remembered = restarted.reply(user, "fresh", question)["response"]
    assert all(fact in remembered for fact in ("Yến Nhi", "Helsinki", "kiến trúc sư"))
    assert all(stale not in remembered for stale in ("Montréal", "Reykjavik", "nha sĩ", "Tổng Giám Đốc", "phi công"))
    other = restarted.reply("other", "fresh", question)["response"]
    assert "Thanh Lam" in other and "Đà Lạt" in other and "Helsinki" not in other


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    messages = ["Mình tên là Phúc Hậu."] + [
        f"Ghi chú {index}. " + "Nhóm cần rà soát tài liệu kỹ thuật trước cuộc họp. " * 14
        for index in range(24)
    ]
    for agent in (baseline, advanced):
        expected_turn_tokens = 0
        expected_prompt_tokens = 0
        for message in messages:
            result = agent.reply("reader", "long", message)
            expected_turn_tokens += estimate_tokens(message) + estimate_tokens(result["response"])
            assert result["prompt_tokens"] >= estimate_tokens(message)
            expected_prompt_tokens += result["prompt_tokens"]
        assert agent.token_usage("long") == expected_turn_tokens
        assert agent.prompt_token_usage("long") == expected_prompt_tokens

    assert advanced.compaction_count("long") > 1
    assert baseline.compaction_count("long") == 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")
    assert "Phúc Hậu" in advanced.reply("reader", "recall", "Mình tên gì?")["response"]
