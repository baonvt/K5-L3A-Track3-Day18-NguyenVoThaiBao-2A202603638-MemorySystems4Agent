from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import TypedDict

from vi_text import normalize_text, split_sentences

PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}

_PERSON = r"(?:mình|tôi|em|tớ)"
_SUBJECT = rf"(?:{_PERSON}\s+)?"
_CURRENT = r"(?:(?:hiện(?: tại)?|bây giờ|giờ|nay|đang|vẫn|đã)\s+)*"
_NAME = rf"(?:{_SUBJECT}tên(?:\s+(?:của\s+)?{_PERSON})?|{_PERSON}\s+là)"
_FIELD_PATTERNS = {
    "name": rf"{_NAME}\s+(?:là\s+)?(.+)",
    "location": (
        rf"(?:(?:nơi ở|chỗ ở)(?: hiện tại)?(?: của {_PERSON})?\s+(?:vẫn\s+)?là"
        rf"|{_CURRENT}{_SUBJECT}{_CURRENT}(?:chuyển (?:đến|tới|ra|về)(?: sống ở)?"
        r"|chuyển sang (?:sống ở|ở|định cư tại)"
        r"|(?:sống|sinh sống|định cư|làm việc) (?:ở|tại)|ở))\s+(.+)"
    ),
    "profession": (
        rf"(?:(?:nghề(?: nghiệp)?|công việc)(?: hiện tại)?(?: của {_PERSON})?"
        rf"(?:\s+thì)?\s*(?:vẫn\s+)?(?:là\s+|:\s*)|{_CURRENT}{_SUBJECT}{_CURRENT}"
        r"(?:làm(?: nghề)?(?!\s+việc\b)|chuyển sang)(?:\s+làm)?\s+)(.+)"
    ),
    "response_style": (
        rf"(?:(?:style|phong cách|kiểu) trả lời(?: (?:{_PERSON} thích|ưa thích))?"
        rf"(?:\s+cũng)?(?:\s+vẫn giữ nguyên)?\s*[:=]?\s*(?:là\s+)?"
        rf"|{_SUBJECT}{_CURRENT}(?:muốn |thích )(?:bạn |câu )?trả lời\s+"
        r"|(?:hãy |bạn )?trả lời\s+)(.+)"
    ),
    "interests": (
        rf"(?:{_SUBJECT}{_CURRENT}(?:quan tâm(?:\s+nhiều)?(?:\s+đến)?|thích|đam mê)"
        rf"|(?:mối quan tâm|sở thích)(?: kỹ thuật)?(?: của {_PERSON})?\s+là)\s+(.+)"
    ),
    "favorite_drink": (
        rf"(?:(?:đồ uống|thức uống) (?:yêu thích|ưa thích)(?: của {_PERSON})?\s+là"
        rf"|{_SUBJECT}thích uống)\s+(.+)"
    ),
    "favorite_food": (
        rf"(?:món ăn (?:yêu thích|ưa thích)(?: của {_PERSON})?\s+là"
        rf"|{_SUBJECT}thích ăn)\s+(.+)"
    ),
    "pet": rf"(?:{_SUBJECT}{_CURRENT}nuôi|(?:thú cưng|vật nuôi)(?: của {_PERSON})?\s+là)\s+(.+)",
}
_FIELD_MATCHERS = {field: re.compile(pattern, re.IGNORECASE) for field, pattern in _FIELD_PATTERNS.items()}
_INTEREST_TECH = re.compile(
    r"\b(?:python|ai|rag|mlops|lập trình|kỹ thuật|hệ thống|dữ liệu|phần mềm|"
    r"công nghệ|bảo mật|robot|(?:máy|deep) học|học máy|machine learning|coding|"
    r"javascript|typescript|rust|sql|devops|cloud|benchmark|kiến trúc|linux)\b",
    re.IGNORECASE,
)
_CLAUSE_START = (
    rf"(?:{_PERSON}\b|{_NAME}\s+là\b|hiện(?: tại)?\b|nghề(?: nghiệp)?\b"
    r"|(?:nơi ở|chỗ ở)\b|(?:đang|vẫn)\s+(?:làm|ở|sống|muốn)\b|(?:style|phong cách) trả lời\b)"
)
_CLAUSE_BOUNDARY = re.compile(
    rf"\s*[;,]\s*(?={_CLAUSE_START}|(?:nhưng|giờ|nay|thực ra|thật ra|bây giờ|hãy|chứ|không phải|chưa chuyển)\b)"
    rf"|\s+(?=(?:nhưng|chứ không|thay vì|dù trước đó|còn trước đây)\b)"
    rf"|\s+và\s+(?={_CLAUSE_START})",
    re.IGNORECASE,
)
_DISCOURSE = re.compile(
    r"^(?:(?:à|ừ|thứ (?:nhất|hai|ba|tư)|ngoài ra|thật ra|thực ra|dài hạn)\s*[:,]?\s+"
    r"|(?:bạn )?(?:nhớ|ghi nhớ)(?: giúp mình)? là\s+|nhưng\s+)",
    re.IGNORECASE,
)
_QUESTION = re.compile(
    r"[?？]|\b(?:là gì|tên gì|nghề gì|con gì|ở đâu|như thế nào|phải không|đúng không|"
    r"có nhớ|nhắc lại|kể lại|tóm tắt)\b",
    re.IGNORECASE,
)
_UNSTABLE = re.compile(
    r"\b(?:chỉ là|câu đùa|nói đùa|nói vui|đùa rằng|giả sử|giả vờ|ví dụ như|"
    r"không còn|không phải|không sống|không ở|không làm|từng|trước đây|lúc đầu|"
    r"đang cân nhắc|có thể sẽ|hay là|ước gì|muốn chuyển|muốn làm|đang định)\b",
    re.IGNORECASE,
)
_TRAVEL = re.compile(r"\b(?:đi họp|đi công tác|du lịch|ghé qua|quán (?:cà phê|ăn)|sân bay|đi nghỉ)\b", re.IGNORECASE)
_NONASSERTIVE_START = re.compile(
    rf"^(?:nếu\b|giả (?:sử|vờ)\b|tạm thời\b|(?:{_PERSON}\s+)?(?:chỉ\s+)?(?:nói đùa|nói vui|đùa rằng)\b)",
    re.IGNORECASE,
)
_VALUE_END = {
    "location": r"\s+(?:từ (?:hôm|tháng|tuần|năm)|trong (?:giai đoạn|thời gian)|vài (?:ngày|tuần|tháng)|để|cùng|như cũ|ở đó)\b",
    "profession": r"\s+(?:cho|tại|ở|cùng|với|để|và đang|không đổi|như cũ)\b",
    "response_style": r"[,;]?\s+(?:thay vì|hơn là|để)\b",
}
_QUERY_FIELDS = {
    "name": r"\btên\b|\blà ai\b",
    "location": rf"\b(?:nơi ở|chỗ ở|địa chỉ|ở đâu|sống ở|đang ở|còn ở|sinh sống|định cư|nơi {_PERSON}\b.*\bsống)\b",
    "profession": r"\b(?:nghề(?: nghiệp)?|công việc|làm gì|chức danh)\b",
    "response_style": r"\b(?:style|phong cách|kiểu trả lời|cách trả lời|trả lời như|kiểu phản hồi)\b",
    "interests": r"\b(?:mối quan tâm|quan tâm|sở thích(?: kỹ thuật)?|thích công nghệ)\b",
    "favorite_drink": r"\b(?:đồ uống|thức uống|thích uống)\b",
    "favorite_food": r"\b(?:món ăn|thích ăn)\b",
    "pet": r"\b(?:thú cưng|vật nuôi|nuôi (?:con|gì)|chó|mèo)\b",
}
_QUERY_MATCHERS = {field: re.compile(pattern, re.IGNORECASE) for field, pattern in _QUERY_FIELDS.items()}
_PROFILE_LOCK = RLock()


def estimate_tokens(text: str) -> int:
    """Estimate one token per four characters, rounded up."""
    return (len(text.strip()) + 3) // 4


def scoped_thread_id(user_id: str, thread_id: str) -> str:
    """Encode the two identifiers without delimiter collisions."""
    return json.dumps((user_id, thread_id), ensure_ascii=False)


@dataclass
class UserProfileStore:
    """Store stable facts in one UTF-8 Markdown profile per user."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if not user_id.strip() or user_id in {".", ".."} or any(char in user_id for char in "/\\:\0"):
            raise ValueError("Invalid user ID")

        # Keep common IDs readable. Encode other IDs to avoid case and Unicode
        # aliases on case-insensitive filesystems.
        encoded = user_id.encode("utf-8")
        if len(encoded) > 100:
            raise ValueError("User ID is too long")
        reserved = re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", user_id)
        directory = user_id if re.fullmatch(r"[a-z0-9_-]+", user_id) and not reserved else "~" + encoded.hex()
        root = self.root_dir.resolve()
        path = root / directory / "User.md"
        if path.resolve() != path:
            raise ValueError("Profile path must stay at its assigned location")
        return path

    def read_text(self, user_id: str) -> str:
        try:
            return self.path_for(user_id).read_bytes().decode("utf-8")
        except FileNotFoundError:
            return ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8")
        # Replace atomically so a reader sees either complete version.
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            draft = Path(stream.name)
            try:
                stream.write(data)
                stream.close()
                draft.replace(path)
            finally:
                draft.unlink(missing_ok=True)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        if not search_text:
            return False
        with _PROFILE_LOCK:
            current = self.read_text(user_id)
            if search_text not in current:
                return False
            self.write_text(user_id, current.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        try:
            return self.path_for(user_id).stat().st_size
        except FileNotFoundError:
            return 0

    def update_facts(self, user_id: str, updates: dict[str, str]) -> str:
        """Upsert recognized fields while retaining free-form Markdown notes."""
        with _PROFILE_LOCK:
            current = self.read_text(user_id)
            facts = _read_fact_lines(current)
            if not updates or all(facts.get(field) == value for field, value in updates.items()):
                return current
            facts.update(updates)
            notes = [line for line in current.splitlines() if not _fact_line(line)]
            intro = "\n".join(notes).strip() or "# User"
            profile = "\n\n".join((intro, "\n".join(_format_facts(facts)))) + "\n"
            self.write_text(user_id, profile)
            return profile


def _fact_line(line: str) -> tuple[str, str] | None:
    if line.startswith("- "):
        field, separator, value = line[2:].partition(": ")
        if separator and field in PROFILE_FIELDS and value.strip():
            return field, value.strip()
    return None


def _read_fact_lines(text: str) -> dict[str, str]:
    return dict(fact for line in text.splitlines() if (fact := _fact_line(line)) is not None)


def _format_facts(facts: dict[str, str]) -> list[str]:
    return [f"- {field}: {facts[field]}" for field in PROFILE_FIELDS if field in facts]


def _clean_value(field: str, value: str) -> str:
    if field in _VALUE_END:
        value = re.split(_VALUE_END[field], value, maxsplit=1, flags=re.IGNORECASE)[0]
    if field == "response_style":
        value = re.sub(r"\bngắn\b(?!\s+gọn\b)", "ngắn gọn", value, flags=re.IGNORECASE)
    if field == "interests":
        topics = re.split(r",\s*(?:và\s+)?|\s+và\s+", value)
        value = ", ".join(topic for topic in topics if _INTEREST_TECH.search(topic))
    return value.strip(" \t.,;:!?\"“”")


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract current, explicitly stated user facts from Vietnamese prose."""
    updates: dict[str, str] = {}
    for sentence in split_sentences(message):
        if _QUESTION.search(sentence):
            continue
        # Remove discourse markers before classifying independent assertions.
        sentence = re.sub(
            r"^(?:[^:]{0,100}\b(?:đính chính|cập nhật|sửa lại)\b[^:]*|dài hạn):\s*",
            "", sentence, flags=re.IGNORECASE,
        )
        nonassertive = _NONASSERTIVE_START.match(sentence) is not None
        for clause in _CLAUSE_BOUNDARY.split(sentence):
            clause = _DISCOURSE.sub("", clause.strip(" ,:;"))
            clause = _DISCOURSE.sub("", clause).rstrip(".!?")
            clause = re.sub(r"^từ (?:hôm nay|tuần này|tháng này|nay)\s+", "", clause, flags=re.IGNORECASE)
            if not clause or _UNSTABLE.search(clause):
                continue
            if nonassertive and not re.match(r"hãy trả lời\b", clause, re.IGNORECASE):
                continue
            if re.match(r"(?:hôm nay|tuần này|có lúc|lúc nãy)\b", clause, re.IGNORECASE):
                continue
            for field, pattern in _FIELD_MATCHERS.items():
                match = pattern.fullmatch(clause)
                if match is None:
                    continue
                if field == "location" and _TRAVEL.search(clause):
                    continue
                if field == "name" and not re.search(r"\btên\b", clause, re.IGNORECASE):
                    # A bare self-introduction is ambiguous with a job or role.
                    if not match[1][0].isupper():
                        continue
                value = _clean_value(field, match[1])
                if field == "response_style" and re.match(r"(?:còn|thêm)\b", value, re.IGNORECASE):
                    continue
                if 0 < len(value) <= 180:
                    updates[field] = value
                    break
    return updates


def offline_response(message: str, facts: dict[str, str]) -> str:
    """Recall the requested facts, with a deterministic acknowledgment otherwise."""
    text = normalize_text(message)
    recall_request = _QUESTION.search(text) or re.search(r"\b(?:tóm tắt|cho (?:mình|tôi|em) biết)\b", text, re.IGNORECASE)
    if recall_request:
        fields = [field for field, matcher in _QUERY_MATCHERS.items() if matcher.search(text)]
        if not fields and re.search(r"\b(?:tóm tắt|nhắc lại)\b.*\b(?:về mình|về tôi)\b", text, re.IGNORECASE):
            fields = list(PROFILE_FIELDS)
        if fields:
            known = [f"{PROFILE_FIELDS[field]}: {facts[field]}" for field in fields if field in facts]
            if known:
                response = "; ".join(known) + "."
                if len(known) < len(fields):
                    response += " Mình chưa có thông tin về các mục còn lại."
                return response
            return "Mình chưa có thông tin đó."
    return "Mình đã nhận thông tin."


def facts_from_context(
    messages: list[dict[str, str]], summary: str = "", profile: str = ""
) -> dict[str, str]:
    facts = _read_fact_lines(summary)
    for message in messages:
        if message["role"] == "user":
            facts.update(extract_profile_updates(message["content"]))
    # Persisted fields can be newer than a thread's cached summary.
    facts.update(extract_profile_updates(profile))
    facts.update(_read_fact_lines(profile))
    return facts


def _merge_summary(previous: str, messages: list[dict[str, str]], max_items: int) -> str:
    facts = _read_fact_lines(previous)
    notes = [line[2:] for line in previous.splitlines() if line.startswith("* ")]
    for message in messages:
        content = message["content"]
        if message["role"] == "user":
            facts.update(extract_profile_updates(content))
        # Keep a small record of other subjects, including context from long
        # turns that also contain a profile update.
        for sentence in split_sentences(content):
            if not extract_profile_updates(sentence):
                excerpt = sentence[:96].rstrip()
                if len(sentence) > 96:
                    excerpt += "…"
                if excerpt not in notes:
                    notes.append(excerpt)
                break
    recent_notes = notes[-max_items:] if max_items > 0 else []
    return "\n".join([*_format_facts(facts), *(f"* {note}" for note in recent_notes)])


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Keep stable facts and up to max_items short topic excerpts."""
    return _merge_summary("", messages, max_items)


class CompactContext(TypedDict):
    messages: list[dict[str, str]]
    summary: str
    compactions: int


@dataclass
class CompactMemoryManager:
    """Keep a verbatim tail and condense the older messages per thread."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, CompactContext] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        context = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = context["messages"]
        messages.append({"role": role, "content": content})
        older_count = len(messages) - max(0, self.keep_messages)
        if older_count <= 0:
            return
        load = estimate_tokens(context["summary"]) + sum(estimate_tokens(message["content"]) for message in messages)
        if load <= self.threshold_tokens:
            return
        context["summary"] = _merge_summary(context["summary"], messages[:older_count], max_items=6)
        del messages[:older_count]
        context["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        data = self.state.get(thread_id)
        if data is None:
            return {"messages": [], "summary": "", "compactions": 0}
        return {
            "messages": [message.copy() for message in data["messages"]],
            "summary": data["summary"],
            "compactions": data["compactions"],
        }

    def compaction_count(self, thread_id: str) -> int:
        data = self.state.get(thread_id)
        return data["compactions"] if data is not None else 0
