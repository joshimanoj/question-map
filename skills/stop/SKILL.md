---
name: stop
description: Disable continuous semantic question-map tracking for the current Codex task. Use only when the user invokes $question-map:stop or explicitly asks to stop question-map updates in this conversation.
---

# Stop Question Map Tracking

1. Resolve the plugin root as two directories above this `SKILL.md`.
2. Run `python3 <plugin-root>/scripts/question_map.py stop`.
3. Confirm that future automatic updates are disabled for this task.
4. Preserve existing graph state and rendered artifacts.
5. Do not delete history or maps.
