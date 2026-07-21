# Persistent state

Use schema version `2` with this shape:

```json
{
  "schema_version": 2,
  "source": {
    "kind": "codex",
    "host_id": "local",
    "conversation_id": "019f...",
    "title": "Task title"
  },
  "checkpoint": {
    "newest_processed_turn_id": "019f...",
    "newest_refined_turn_id": "019f...",
    "processed_at": "ISO-8601 timestamp",
    "history_complete": true
  },
  "freshness": {
    "captured_count": 13,
    "awaiting_refinement_count": 5,
    "is_current": false,
    "semantic_status": "pending",
    "last_provisional_at": "ISO-8601 timestamp",
    "last_refined_at": "ISO-8601 timestamp"
  },
  "turn_revisions": {},
  "questions": [],
  "relationships": [],
  "artifact": {
    "output_path": "absolute standalone HTML path",
    "source_fragment_path": "absolute fragment path",
    "last_rendered_turn_id": "019f..."
  },
  "counts": {"answered": 0, "partial": 0, "open": 0}
}
```

Each question requires stable `id`, `label`, `original_text`, `source_turn_id`, `source_index`, `sequence`, `primary_parent_id`, `status`, `answer_summary`, `remaining_gap`, `last_evaluated_turn_id`, `aliases`, and `refinement_status`. Status values are retained for schema compatibility and optional summaries but are not rendered as completion judgments. Pursued/not-pursued presentation is derived from later user questions and semantic relationships.

Each relationship requires stable `id`, `from_id`, `to_id`, `type`, `evidence`, and `source_turn_id`.

Only the locked graph commit path may write live state. Semantic workers return patches and never replace graph snapshots. Write atomically, preserve provisional state after failures, and keep IDs and the artifact path stable.
