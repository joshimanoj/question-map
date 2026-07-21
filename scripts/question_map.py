#!/usr/bin/env python3
"""Two-stage provisional capture and semantic refinement for question-map."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from graph_pipeline import (
    apply_refinement,
    atomic_write_json,
    capture_provisional,
    conversation_turns,
    graph_lock,
    initial_graph,
    load_graph,
    locked_commit,
    records_from_bytes,
    refresh_freshness,
    source_turn_id,
    utc_now,
)
from render_question_map import render_graph


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
WORKER_ROOT = PLUGIN_ROOT / "workers"
CODEX_ROOT = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
STATE_ROOT = Path(
    os.environ.get("THREAD_QUESTION_MAP_STATE_ROOT", CODEX_ROOT / "state" / "map-thread-questions")
).expanduser()
CONTROL_ROOT = STATE_ROOT / "hook-control"
PENDING_ROOT = STATE_ROOT / "pending"
LOCK_ROOT = STATE_ROOT / "worker-locks"
TRACKING_MODE = "continuous-opt-in"
SEMANTIC_BATCH_SIZE = 2


def read_payload() -> dict[str, Any]:
    try:
        value = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return {}
    return value if isinstance(value, dict) else {}


def safe_id(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in value)


def control_path(session_id: str) -> Path:
    return CONTROL_ROOT / f"{safe_id(session_id)}.json"


def current_session_id(explicit: str | None = None) -> str:
    session_id = explicit or os.environ.get("CODEX_THREAD_ID", "")
    if not session_id:
        raise RuntimeError("current Codex task ID is unavailable")
    return session_id


def load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default.copy()
    return value if isinstance(value, dict) else default.copy()


def find_graph_state(session_id: str) -> Path | None:
    exact = STATE_ROOT / f"codex--local--{safe_id(session_id)}.json"
    if exact.exists():
        return exact
    if not STATE_ROOT.exists():
        return None
    for candidate in STATE_ROOT.glob("*.json"):
        value = load_json(candidate, {})
        source = value.get("source")
        if isinstance(source, dict) and str(source.get("conversation_id")) == session_id:
            return candidate
    return None


def validate_graph(path: Path, expected_session_id: str) -> dict[str, Any]:
    value = load_json(path, {})
    if value.get("schema_version") != 2:
        raise ValueError("graph state must use schema version 2")
    source = value.get("source")
    if not isinstance(source, dict) or str(source.get("conversation_id")) != expected_session_id:
        raise ValueError("graph source identity changed")
    if not isinstance(value.get("questions"), list) or not isinstance(value.get("relationships"), list):
        raise ValueError("graph questions or relationships are missing")
    return value


def stable_artifact_path(cwd: str) -> Path:
    return (Path(cwd or os.getcwd()) / "outputs" / "live-question-map.html").resolve()


def write_placeholder(path: Path, session_id: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Live Question Map</title>
<style>:root{{--background:#111827;--foreground:#e8edf5;--card:#1f2937;--muted:#a8b3c4;--border:#475569}}body{{margin:0;padding:32px;background:var(--background);color:var(--foreground);font-family:ui-sans-serif,system-ui,sans-serif}}main{{max-width:680px;margin:12vh auto;padding:24px;border:1px solid var(--border);border-radius:12px;background:var(--card)}}p{{color:var(--muted);line-height:1.5}}</style></head>
<body><main><h1>Live Question Map</h1><p>Question capture is armed. The stable file will be replaced immediately after the next completed turn.</p><p><small>Task {session_id}</small></p></main></body></html>"""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(html, encoding="utf-8")
    temporary.replace(path)


def message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    return "\n\n".join(
        str(item.get("text")).strip()
        for item in content
        if isinstance(item, dict) and isinstance(item.get("text"), str) and item.get("text").strip()
    )


def unwrap_delegated_input(value: str) -> str:
    match = re.search(r"<input>\s*(.*?)\s*</input>", value, flags=re.DOTALL)
    return match.group(1).strip() if match else value.strip()


def compact_transcript_delta(delta: bytes) -> bytes:
    """Keep canonical user messages and final assistant answers from rollout JSONL."""
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in delta.decode("utf-8", errors="replace").splitlines():
        try:
            record = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload") if isinstance(record, dict) else None
        if not isinstance(payload, dict):
            continue
        role = text = turn_id = ""
        if record.get("type") == "response_item" and payload.get("type") == "message":
            role = str(payload.get("role") or "")
            if role == "assistant" and payload.get("phase") not in {None, "final_answer"}:
                continue
            text = message_text(payload.get("content"))
            metadata = payload.get("internal_chat_message_metadata_passthrough")
            if isinstance(metadata, dict):
                turn_id = str(metadata.get("turn_id") or "")
        elif record.get("type") == "event_msg" and payload.get("type") in {"user_message", "agent_message"}:
            role = "user" if payload.get("type") == "user_message" else "assistant"
            if role == "assistant" and payload.get("phase") not in {None, "final_answer"}:
                continue
            text = str(payload.get("message") or "").strip()
            turn_id = str(payload.get("turn_id") or "")
        else:
            continue
        if role not in {"user", "assistant"} or not text:
            continue
        if role == "user":
            text = unwrap_delegated_input(text)
            if "<recommended_plugins>" in text and "# AGENTS.md instructions" in text:
                continue
        key = (role, text)
        if key in seen:
            continue
        seen.add(key)
        records.append({"turn_id": turn_id, "role": role, "text": text})
    if not records:
        return b""
    return ("\n".join(json.dumps(item, ensure_ascii=False) for item in records) + "\n").encode("utf-8")


def pending_dir(session_id: str) -> Path:
    return PENDING_ROOT / safe_id(session_id)


def lock_path(session_id: str) -> Path:
    return LOCK_ROOT / f"{safe_id(session_id)}.json"


def queue_turn(session_id: str, turn: dict[str, Any], end_offset: int) -> Path:
    directory = pending_dir(session_id)
    directory.mkdir(parents=True, exist_ok=True)
    turn_id = str(turn["turn_id"])
    destination = directory / f"{safe_id(turn_id)}.json"
    with graph_lock(directory / ".queue"):
        if destination.exists():
            return destination
        envelope = {
            "turn_id": turn_id,
            "end_offset": end_offset,
            "queued_at": utc_now(),
            "attempts": 0,
            "question_ids": list(turn.get("question_ids") or []),
            "records": list(turn.get("records") or []),
        }
        atomic_write_json(destination, envelope)
    return destination


def process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def worker_is_running(session_id: str) -> bool:
    path = lock_path(session_id)
    value = load_json(path, {})
    if process_exists(int(value.get("pid", 0) or 0)):
        return True
    path.unlink(missing_ok=True)
    return False


def acquire_worker_lock(session_id: str) -> bool:
    path = lock_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"pid": os.getpid(), "started_at": utc_now()}, handle)
        handle.write("\n")
    return True


def spawn_worker(session_id: str) -> None:
    if worker_is_running(session_id):
        return
    environment = os.environ.copy()
    environment["THREAD_QUESTION_MAP_NESTED"] = "1"
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "worker", session_id],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
        start_new_session=True,
        close_fds=True,
    )


def renderer_for(graph: dict[str, Any], cwd: str) -> None:
    artifact = graph.setdefault("artifact", {})
    output = stable_artifact_path(cwd)
    artifact["output_path"] = str(output)
    fragment_value = str(artifact.get("source_fragment_path") or "")
    render_graph(graph, output, Path(fragment_value).expanduser() if fragment_value else None)


def fallback_graph(session_id: str, cwd: str) -> dict[str, Any]:
    return initial_graph(session_id, cwd, stable_artifact_path(cwd))


def capture_and_render(
    session_id: str, graph_path: Path, cwd: str, turns: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    def mutate(graph: dict[str, Any]) -> list[dict[str, Any]]:
        graph.setdefault("artifact", {})["output_path"] = str(stable_artifact_path(cwd))
        return capture_provisional(graph, turns)

    return locked_commit(
        graph_path,
        fallback_graph(session_id, cwd),
        mutate,
        lambda graph: renderer_for(graph, cwd),
    )


def semantic_timeout() -> int:
    try:
        requested = int(os.environ.get("THREAD_QUESTION_MAP_SEMANTIC_TIMEOUT", "55"))
    except ValueError:
        requested = 55
    return max(45, min(60, requested))


def run_semantic_refinement(
    session_id: str, graph_snapshot: dict[str, Any], envelopes: list[dict[str, Any]]
) -> dict[str, Any]:
    if os.environ.get("THREAD_QUESTION_MAP_DRY_RUN") == "1":
        return {"question_updates": [], "relationships": []}
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("codex executable not found")
    with tempfile.TemporaryDirectory(prefix="question-map-refine-") as temp_name:
        root = Path(temp_name)
        atomic_write_json(root / "graph-snapshot.json", graph_snapshot)
        atomic_write_json(root / "batch.json", {"turns": envelopes})
        instruction = (WORKER_ROOT / "semantic-worker.md").read_text(encoding="utf-8")
        schema = WORKER_ROOT / "refinement-schema.json"
        output = root / "refinement.json"
        prompt = instruction + "\nThe two input files are in the current directory."
        model = os.environ.get("THREAD_QUESTION_MAP_SEMANTIC_MODEL", "gpt-5.6-luna")
        command = [
            codex, "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "read-only", "--cd", str(root),
            "--model", model, "-c", 'model_reasoning_effort="low"', "--output-schema", str(schema),
            "--output-last-message", str(output), prompt,
        ]
        environment = os.environ.copy()
        environment["THREAD_QUESTION_MAP_NESTED"] = "1"
        completed = subprocess.run(
            command,
            cwd=root,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=semantic_timeout(),
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip().splitlines()
            raise RuntimeError(detail[-1] if detail else "semantic refinement failed")
        patch = load_json(output, {})
        if not isinstance(patch.get("question_updates"), list) or not isinstance(patch.get("relationships"), list):
            raise RuntimeError("semantic refinement returned an invalid patch")
        return patch


def worker(session_id: str) -> int:
    if not acquire_worker_lock(session_id):
        return 0
    path = control_path(session_id)
    failed = False
    try:
        while True:
            batch_paths = sorted(pending_dir(session_id).glob("*.json"))[:SEMANTIC_BATCH_SIZE]
            if not batch_paths:
                break
            envelopes = [load_json(item, {}) for item in batch_paths]
            envelopes = [item for item in envelopes if item]
            if not envelopes:
                for item in batch_paths:
                    item.unlink(missing_ok=True)
                continue
            control = load_json(path, {})
            graph_path = Path(str(control.get("graph_path") or STATE_ROOT / f"codex--local--{safe_id(session_id)}.json")).expanduser()
            cwd = str(control.get("cwd") or "")
            with graph_lock(graph_path):
                snapshot = validate_graph(graph_path, session_id)
            control.update({"worker_status": "refining", "active_batch_size": len(envelopes), "last_refinement_started_at": utc_now()})
            atomic_write_json(path, control)
            started = time.monotonic()
            try:
                patch = run_semantic_refinement(session_id, snapshot, envelopes)
                turn_ids = [str(item.get("turn_id") or "") for item in envelopes]
                question_ids = [str(qid) for item in envelopes for qid in item.get("question_ids", [])]
                locked_commit(
                    graph_path,
                    fallback_graph(session_id, cwd),
                    lambda graph: apply_refinement(graph, patch, turn_ids, question_ids),
                    lambda graph: renderer_for(graph, cwd),
                )
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                failed = True
                for batch_path, envelope in zip(batch_paths, envelopes):
                    envelope["attempts"] = int(envelope.get("attempts", 0) or 0) + 1
                    envelope["last_error"] = str(error)
                    envelope["last_failed_at"] = utc_now()
                    atomic_write_json(batch_path, envelope)
                control.update({
                    "last_error": str(error), "last_failed_at": utc_now(),
                    "pending_count": len(list(pending_dir(session_id).glob("*.json"))),
                    "worker_status": "retry_pending",
                    "last_semantic_latency_seconds": round(time.monotonic() - started, 3),
                })
                atomic_write_json(path, control)
                break
            for batch_path in batch_paths:
                batch_path.unlink(missing_ok=True)
            remaining = len(list(pending_dir(session_id).glob("*.json")))
            control = load_json(path, {})
            control.update({
                "pending_count": remaining,
                "transcript_offset": max(int(item.get("end_offset", 0) or 0) for item in envelopes),
                "last_processed_turn_id": str(envelopes[-1].get("turn_id") or ""),
                "last_update_at": utc_now(), "last_update_mode": "async-semantic-refinement",
                "last_error": None, "worker_status": "idle" if remaining == 0 else "queued",
                "last_semantic_latency_seconds": round(time.monotonic() - started, 3),
                "last_semantic_batch_size": len(envelopes),
            })
            atomic_write_json(path, control)
    finally:
        lock_path(session_id).unlink(missing_ok=True)
    if not failed and any(pending_dir(session_id).glob("*.json")):
        spawn_worker(session_id)
    return 0


def hook_stop(payload: dict[str, Any]) -> int:
    if os.environ.get("THREAD_QUESTION_MAP_NESTED") == "1":
        return 0
    session_id = str(payload.get("session_id") or "")
    if not session_id:
        return 0
    path = control_path(session_id)
    control = load_json(path, {})
    if control.get("enabled") is not True or control.get("tracking_mode") != TRACKING_MODE:
        return 0
    transcript_value = payload.get("transcript_path")
    transcript_path = Path(str(transcript_value)).expanduser() if transcript_value else None
    if transcript_path is None or not transcript_path.is_file():
        control.update({"last_error": "Transcript unavailable", "last_seen_at": utc_now()})
        atomic_write_json(path, control)
        return 0
    graph_path = find_graph_state(session_id) or STATE_ROOT / f"codex--local--{safe_id(session_id)}.json"
    current_size = transcript_path.stat().st_size
    capture_offset = int(control.get("capture_offset", control.get("transcript_offset", 0)) or 0)
    with transcript_path.open("rb") as source:
        source.seek(min(capture_offset, current_size))
        compact_delta = compact_transcript_delta(source.read())
    records = records_from_bytes(compact_delta)
    turns = conversation_turns(records)
    cwd = str(control.get("cwd") or payload.get("cwd") or "")
    started = time.monotonic()
    captured = capture_and_render(session_id, graph_path, cwd, turns) if turns else []
    for turn in captured:
        queue_turn(session_id, turn, current_size)
    control = load_json(path, {})
    control.update({
        "capture_offset": current_size, "last_seen_at": utc_now(), "graph_path": str(graph_path),
        "transcript_path": str(transcript_path), "cwd": cwd,
        "provisional_render_latency_seconds": round(time.monotonic() - started, 4),
        "pending_count": len(list(pending_dir(session_id).glob("*.json"))),
    })
    if captured:
        control.update({
            "turn_count": int(control.get("turn_count", 0) or 0) + len(captured),
            "last_queued_turn_id": str(captured[-1].get("turn_id") or ""),
            "last_queued_at": utc_now(), "worker_status": "queued",
        })
    atomic_write_json(path, control)
    if captured:
        if os.environ.get("THREAD_QUESTION_MAP_SYNC_WORKER") == "1":
            worker(session_id)
        elif os.environ.get("THREAD_QUESTION_MAP_DISABLE_WORKER") != "1":
            spawn_worker(session_id)
    return 0


def start_tracking(session_id: str) -> int:
    path = control_path(session_id)
    previous = load_json(path, {})
    cwd = os.getcwd()
    artifact_path = stable_artifact_path(cwd)
    graph_path = find_graph_state(session_id)
    if graph_path is None or not artifact_path.is_file():
        write_placeholder(artifact_path, session_id)
    control = {
        **previous, "enabled": True, "tracking_mode": TRACKING_MODE, "session_id": session_id,
        "cwd": cwd, "artifact_path": str(artifact_path),
        "turn_count": int(previous.get("turn_count", 0) or 0), "transcript_offset": 0,
        "capture_offset": 0, "started_at": utc_now(), "last_error": None, "worker_status": "armed",
    }
    atomic_write_json(path, control)
    print(json.dumps({
        "status": "enabled", "session_id": session_id, "artifact_path": str(artifact_path),
        "artifact_markdown": f"[Open Live Question Map](<{artifact_path}>)", "publish_on_start": True,
    }))
    return 0


def stop_tracking(session_id: str) -> int:
    path = control_path(session_id)
    control = load_json(path, {})
    control.update({"enabled": False, "tracking_mode": "disabled", "session_id": session_id, "stopped_at": utc_now(), "worker_status": "disabled"})
    atomic_write_json(path, control)
    print(json.dumps({"status": "disabled", "session_id": session_id}))
    return 0


def find_transcript(session_id: str) -> Path:
    control = load_json(control_path(session_id), {})
    remembered = str(control.get("transcript_path") or "")
    if remembered and Path(remembered).expanduser().is_file():
        return Path(remembered).expanduser()
    candidates = sorted((CODEX_ROOT / "sessions").glob(f"**/rollout-*{session_id}.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True)
    if not candidates:
        raise RuntimeError("current task transcript is unavailable")
    return candidates[0]


def show_map(session_id: str) -> int:
    graph_path = find_graph_state(session_id)
    if graph_path is None:
        control = load_json(control_path(session_id), {})
        placeholder_value = str(control.get("artifact_path") or "")
        placeholder = Path(placeholder_value).expanduser() if placeholder_value else None
        if placeholder is not None and placeholder.is_file():
            print(placeholder.resolve())
            return 0
        raise RuntimeError("no question map exists for this task; run $question-map:map or $question-map:start first")
    control = load_json(control_path(session_id), {})
    cwd = str(control.get("cwd") or os.getcwd())
    locked_commit(graph_path, fallback_graph(session_id, cwd), lambda graph: refresh_freshness(graph), lambda graph: renderer_for(graph, cwd))
    print(stable_artifact_path(cwd))
    return 0


def map_once(session_id: str) -> int:
    transcript_path = find_transcript(session_id)
    compact = compact_transcript_delta(transcript_path.read_bytes())
    turns = conversation_turns(records_from_bytes(compact))
    if not turns:
        raise RuntimeError("the current task contains no mappable conversation turns")
    graph_path = find_graph_state(session_id) or STATE_ROOT / f"codex--local--{safe_id(session_id)}.json"
    control = load_json(control_path(session_id), {})
    cwd = str(control.get("cwd") or os.getcwd())
    captured = capture_and_render(session_id, graph_path, cwd, turns)
    end_offset = transcript_path.stat().st_size
    for turn in captured:
        queue_turn(session_id, turn, end_offset)
    control.update({
        "session_id": session_id, "cwd": cwd, "graph_path": str(graph_path),
        "transcript_path": str(transcript_path), "capture_offset": end_offset,
        "pending_count": len(list(pending_dir(session_id).glob("*.json"))),
        "last_update_at": utc_now(), "last_update_mode": "one-time-provisional", "last_error": None,
        "worker_status": "queued",
    })
    if control.get("tracking_mode") != TRACKING_MODE:
        control.update({"enabled": False, "tracking_mode": "one-time"})
    atomic_write_json(control_path(session_id), control)
    if os.environ.get("THREAD_QUESTION_MAP_DISABLE_WORKER") != "1":
        spawn_worker(session_id)
    print(stable_artifact_path(cwd))
    return 0


def main() -> int:
    commands = {"hook-stop", "start", "show", "stop", "map", "worker", "user-prompt"}
    if len(sys.argv) not in {2, 3} or sys.argv[1] not in commands:
        print("usage: question_map.py hook-stop|start|show|stop|map|worker [session-id]", file=sys.stderr)
        return 2
    command = sys.argv[1]
    if command == "worker":
        return worker(sys.argv[2]) if len(sys.argv) == 3 else 2
    if command == "user-prompt":
        return 0
    if command == "hook-stop":
        return hook_stop(read_payload())
    try:
        session_id = current_session_id(sys.argv[2] if len(sys.argv) == 3 else None)
        if command == "start":
            return start_tracking(session_id)
        if command == "stop":
            return stop_tracking(session_id)
        if command == "show":
            return show_map(session_id)
        return map_once(session_id)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
