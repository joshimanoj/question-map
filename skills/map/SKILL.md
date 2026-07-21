---
name: map
description: Build and display a complete semantic question map for the current Codex task once, without enabling continuous background tracking. Use when the user invokes $question-map:map or asks for a one-time question map of the current conversation.
---

# Map Questions Once

Capture a complete provisional map from the current task history without enabling future updates, then refine it asynchronously.

## Invocation workflow

1. Resolve this plugin root as two directories above this `SKILL.md`.
2. Run `python3 <plugin-root>/scripts/question_map.py map`.
3. Return as soon as the stable HTML contains all deterministically captured questions. Semantic refinement continues in batches of at most two turns.
4. Return the printed absolute HTML path as a Markdown link.
5. State that continuous tracking remains disabled unless it was already enabled.

## Capture contract

- Split every explicit question or clear explanation/comparison request in one user message into a separate node.
- Preserve their shared `source_turn_id` and assign stable `source_index` values in message order.
- Never combine a multi-question prompt into one card.
- Retain original wording for click actions.
- Extract questions only from user messages; never create suggested questions or treat assistant questions as user questions.
- Treat `continue`, `next`, and `go deeper` as navigation unless they introduce a new requested branch.
- Preserve stable question IDs across updates.

## Asynchronous semantic refinement

- The dedicated worker preserves question IDs while refining parents, typed cross-links, answer status, summaries, aliases, and gaps.
- The worker returns a patch; it never writes live graph state.
- A single locked commit path merges patches without replacing newer provisional nodes.

## Artifact and verification

- Use the deterministic renderer and one stable `outputs/live-question-map.html` path.
- Verify every captured user request is represented.
- Verify multi-question messages are split with correct branching.
- Confirm no visible node was invented by the assistant.
- Confirm state and artifact identify the current conversation and newest captured turn.
- Report captured and awaiting-refinement counts.
