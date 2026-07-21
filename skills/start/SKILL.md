---
name: start
description: Enable continuous semantic question-map tracking for the current Codex task. Use only when the user invokes $question-map:start or explicitly asks to start continuously tracking questions in this conversation.
---

# Start Question Map Tracking

1. Resolve the plugin root as two directories above this `SKILL.md`.
2. Run `python3 <plugin-root>/scripts/question_map.py start`.
3. Confirm that tracking is enabled for this task only.
4. Read `artifact_markdown` from the command's JSON output and include that exact clickable file link once in the final response. This explicit handoff registers the stable placeholder with the task; creating the file silently is insufficient.
5. Confirm that **Live Question Map** is now available from the task. Explain that each completed turn is captured deterministically into the stable file first, then refined semantically in batches of at most two turns.
6. Do not open the map automatically. Publishing the one start link is mandatory even when the user did not ask to show the map.

Never imply that other tasks are enabled. The global hook must remain a no-op for tasks without an explicit opt-in record.
