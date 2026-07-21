#!/usr/bin/env python3
"""Deterministic capture and serialized graph commits for question-map."""

from __future__ import annotations

import fcntl
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator


EXPLANATION_REQUEST = re.compile(
    r"^(?:please\s+)?(?:explain|compare|contrast|describe|clarify|summarize|"
    r"walk\s+me\s+through|help\s+me\s+understand|tell\s+me\s+(?:how|why|what)|"
    r"show\s+me\s+(?:how|why|what))\b",
    re.IGNORECASE,
)
LIST_PREFIX = re.compile(r"^\s*(?:[-*•]|\d+[.)]|[a-zA-Z][.)])\s+")
INJECTED_BLOCK = re.compile(
    r"^\s*<(?:skill|environment_context|recommended_plugins|codex_delegation)\b",
    re.IGNORECASE,
)
SKILL_MARKDOWN_LINK = re.compile(r"\[\$[\w-]+:[\w-]+\]\([^)]*\)")
SKILL_TOKEN = re.compile(r"\$[\w-]+:[\w-]+")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_token(*parts: object, prefix: str) -> str:
    raw = "\x1f".join(str(part) for part in parts).encode("utf-8")
    return f"{prefix}-{hashlib.sha256(raw).hexdigest()[:16]}"


def source_turn_id(record: dict[str, Any]) -> str:
    explicit = str(record.get("turn_id") or "").strip()
    if explicit:
        return explicit
    return stable_token(str(record.get("text") or ""), prefix="turn")


def is_conversation_user_text(text: str) -> bool:
    stripped = text.strip()
    if not stripped or INJECTED_BLOCK.match(stripped):
        return False
    # A skill chip may prefix a real user request. Ignore the invocation itself,
    # but retain and capture any conversational text that follows it.
    remainder = SKILL_MARKDOWN_LINK.sub("", stripped)
    remainder = SKILL_TOKEN.sub("", remainder)
    return bool(remainder.strip(" \t\r\n:;,-\u2013\u2014"))


def _clean_candidate(value: str) -> str:
    value = SKILL_MARKDOWN_LINK.sub("", value)
    value = SKILL_TOKEN.sub("", value)
    value = LIST_PREFIX.sub("", value.strip())
    value = re.sub(r"\s+", " ", value).strip(" \t-–—")
    return value


def extract_requests(text: str) -> list[str]:
    """Extract explicit questions and unambiguous explanation/comparison requests."""
    if not is_conversation_user_text(text):
        return []
    candidates: list[tuple[int, str]] = []
    offset = 0
    for line in text.splitlines() or [text]:
        cleaned = _clean_candidate(line)
        if not cleaned:
            offset += len(line) + 1
            continue
        for match in re.finditer(r"[^.!?]+(?:[.!?]|$)", cleaned):
            request = _clean_candidate(match.group(0))
            if request.endswith("?") or EXPLANATION_REQUEST.match(request):
                candidates.append((offset + match.start(), request.rstrip(".")))
        offset += len(line) + 1

    seen: set[str] = set()
    result: list[str] = []
    for _, candidate in sorted(candidates, key=lambda item: item[0]):
        key = re.sub(r"\W+", " ", candidate.casefold()).strip()
        if key and key not in seen:
            seen.add(key)
            result.append(candidate)
    return result


def records_from_bytes(compact_delta: bytes) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in compact_delta.decode("utf-8", errors="replace").splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            records.append(value)
    return records


def conversation_turns(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group compact transcript records into user turns with following assistant answers."""
    turns: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    for record in records:
        role = str(record.get("role") or "")
        text = str(record.get("text") or "").strip()
        if role == "user":
            if not is_conversation_user_text(text):
                continue
            turn_id = source_turn_id(record)
            if turn_id in by_id:
                current = by_id[turn_id]
                continue
            current = {"turn_id": turn_id, "records": [{**record, "turn_id": turn_id}]}
            by_id[turn_id] = current
            turns.append(current)
        elif role == "assistant" and current is not None and text:
            current["records"].append(record)
    return turns


def refresh_freshness(graph: dict[str, Any], semantic_status: str | None = None) -> None:
    questions = [item for item in graph.get("questions", []) if isinstance(item, dict)]
    pending = sum(1 for item in questions if item.get("refinement_status") != "current")
    freshness = graph.setdefault("freshness", {})
    freshness["captured_count"] = len(questions)
    freshness["awaiting_refinement_count"] = pending
    freshness["is_current"] = pending == 0
    if semantic_status is not None:
        freshness["semantic_status"] = semantic_status
    elif pending == 0:
        freshness["semantic_status"] = "current"


def initial_graph(session_id: str, cwd: str, output_path: Path) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "source": {
            "kind": "codex",
            "host_id": "local",
            "conversation_id": session_id,
            "title": Path(cwd).name if cwd else "Codex conversation",
        },
        "checkpoint": {
            "newest_processed_turn_id": None,
            "newest_refined_turn_id": None,
            "processed_at": utc_now(),
            "history_complete": True,
        },
        "turn_revisions": {},
        "questions": [],
        "relationships": [],
        "artifact": {
            "output_path": str(output_path.resolve()),
            "source_fragment_path": "",
            "last_rendered_turn_id": None,
        },
        "counts": {"answered": 0, "partial": 0, "open": 0},
        "freshness": {
            "captured_count": 0,
            "awaiting_refinement_count": 0,
            "is_current": True,
            "semantic_status": "current",
            "last_provisional_at": None,
            "last_refined_at": None,
        },
    }


@contextmanager
def graph_lock(graph_path: Path) -> Iterator[None]:
    lock = graph_path.with_suffix(graph_path.suffix + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_graph(path: Path, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return fallback
    return value if isinstance(value, dict) else fallback


def capture_provisional(graph: dict[str, Any], turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    questions = graph.setdefault("questions", [])
    existing = {
        (str(item.get("source_turn_id")), int(item.get("source_index", 0))): item
        for item in questions
        if isinstance(item, dict)
    }
    sequence = max((int(item.get("sequence", 0)) for item in questions if isinstance(item, dict)), default=0)
    captured: list[dict[str, Any]] = []
    previous_id = str(questions[-1].get("id")) if questions else ""
    now = utc_now()
    revisions = graph.setdefault("turn_revisions", {})
    for turn in turns:
        turn_id = str(turn["turn_id"])
        user_record = next(
            (item for item in turn.get("records", []) if item.get("role") == "user"), None
        )
        requests = extract_requests(str(user_record.get("text") or "")) if user_record else []
        question_ids: list[str] = []
        first_id = ""
        for source_index, request in enumerate(requests):
            key = (turn_id, source_index)
            item = existing.get(key)
            if item is None:
                sequence += 1
                question_id = stable_token(turn_id, source_index, prefix="q")
                parent_id = first_id or previous_id or None
                item = {
                    "id": question_id,
                    "label": request[:120],
                    "original_text": request,
                    "source_turn_id": turn_id,
                    "source_index": source_index,
                    "sequence": sequence,
                    "primary_parent_id": parent_id,
                    "status": "open",
                    "answer_summary": "",
                    "remaining_gap": "Awaiting semantic refinement.",
                    "last_evaluated_turn_id": None,
                    "aliases": [],
                    "refinement_status": "pending",
                    "captured_at": now,
                }
                questions.append(item)
                existing[key] = item
            question_ids.append(str(item["id"]))
            first_id = first_id or str(item["id"])
            previous_id = str(item["id"])
        turn["question_ids"] = question_ids
        revisions[turn_id] = {
            **(revisions.get(turn_id) if isinstance(revisions.get(turn_id), dict) else {}),
            "captured_at": now,
            "question_ids": question_ids,
        }
        captured.append(turn)
        graph["checkpoint"]["newest_processed_turn_id"] = turn_id
    graph["checkpoint"]["processed_at"] = now
    graph.setdefault("freshness", {})["last_provisional_at"] = now
    refresh_freshness(graph, "pending" if any(turn.get("question_ids") for turn in captured) else None)
    _refresh_counts(graph)
    return captured


def _refresh_counts(graph: dict[str, Any]) -> None:
    counts = {"answered": 0, "partial": 0, "open": 0}
    for question in graph.get("questions", []):
        status = str(question.get("status") or "open")
        counts[status if status in counts else "open"] += 1
    graph["counts"] = counts


def apply_refinement(
    graph: dict[str, Any], patch: dict[str, Any], turn_ids: list[str], question_ids: list[str]
) -> None:
    by_id = {str(item.get("id")): item for item in graph.get("questions", []) if isinstance(item, dict)}
    allowed_fields = {
        "label", "primary_parent_id", "status", "answer_summary", "remaining_gap", "aliases"
    }
    for update in patch.get("question_updates", []):
        if not isinstance(update, dict) or str(update.get("id")) not in by_id:
            continue
        target = by_id[str(update["id"])]
        for field in allowed_fields:
            if field in update:
                target[field] = update[field]
        target["last_evaluated_turn_id"] = turn_ids[-1] if turn_ids else None
    for question in by_id.values():
        parent_id = question.get("primary_parent_id")
        if parent_id not in by_id or parent_id == question.get("id"):
            question["primary_parent_id"] = None
            continue
        visited = {str(question.get("id"))}
        cursor = str(parent_id)
        while cursor in by_id:
            if cursor in visited:
                question["primary_parent_id"] = None
                break
            visited.add(cursor)
            next_parent = by_id[cursor].get("primary_parent_id")
            if not next_parent:
                break
            cursor = str(next_parent)
    for question_id in question_ids:
        if question_id in by_id:
            by_id[question_id]["refinement_status"] = "current"

    relationships = [
        item for item in graph.get("relationships", [])
        if isinstance(item, dict) and str(item.get("source_turn_id")) not in set(turn_ids)
    ]
    valid_types = {"breaks_down", "clarifies", "depends_on", "challenges", "corrects", "returns_to"}
    seen = {(item.get("from_id"), item.get("to_id"), item.get("type")) for item in relationships}
    for relation in patch.get("relationships", []):
        if not isinstance(relation, dict):
            continue
        from_id, to_id = str(relation.get("from_id") or ""), str(relation.get("to_id") or "")
        kind = str(relation.get("type") or "")
        if kind == "breaks_down" and from_id in by_id and to_id in by_id:
            if by_id[from_id].get("primary_parent_id") == to_id:
                from_id, to_id = to_id, from_id
        key = (from_id, to_id, kind)
        if from_id not in by_id or to_id not in by_id or kind not in valid_types or key in seen:
            continue
        requested_source = str(relation.get("source_turn_id") or "")
        source_id = requested_source if requested_source in turn_ids else (turn_ids[-1] if turn_ids else "")
        relationships.append({
            "id": stable_token(from_id, to_id, kind, prefix="r"),
            "from_id": from_id,
            "to_id": to_id,
            "type": kind,
            "evidence": str(relation.get("evidence") or "Semantic refinement."),
            "source_turn_id": source_id,
        })
        seen.add(key)
    graph["relationships"] = relationships
    now = utc_now()
    for turn_id in turn_ids:
        revision = graph.setdefault("turn_revisions", {}).setdefault(turn_id, {})
        revision["refined_at"] = now
    graph["checkpoint"]["newest_refined_turn_id"] = turn_ids[-1] if turn_ids else None
    graph.setdefault("freshness", {})["last_refined_at"] = now
    refresh_freshness(graph)
    _refresh_counts(graph)


def locked_commit(
    graph_path: Path,
    fallback: dict[str, Any],
    mutator: Callable[[dict[str, Any]], Any],
    renderer: Callable[[dict[str, Any]], None],
) -> Any:
    """The sole live-state commit path; serialize state and matching HTML together."""
    with graph_lock(graph_path):
        graph = load_graph(graph_path, fallback)
        result = mutator(graph)
        graph.setdefault("artifact", {})["last_rendered_turn_id"] = graph.get("checkpoint", {}).get(
            "newest_processed_turn_id"
        )
        atomic_write_json(graph_path, graph)
        renderer(graph)
        return result
