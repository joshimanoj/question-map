---
name: show
description: Render and open the latest existing semantic question map for the current Codex task without changing tracking state. Use when the user invokes $question-map:show or asks to display or open the map already maintained for this conversation.
---

# Show Question Map

1. Resolve the plugin root as two directories above this `SKILL.md`.
2. Run `python3 <plugin-root>/scripts/question_map.py show`.
3. Return the printed absolute HTML path as a Markdown link.
4. Do not enable or disable tracking.
5. If no map exists yet, say so and suggest `$question-map:map` for an immediate one-time build or waiting briefly after `$question-map:start`.

Report the freshness sentence shown in the map when semantic refinement is pending. The HTML refreshes itself while pending and stops when current.
