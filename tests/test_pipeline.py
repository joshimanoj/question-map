from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from graph_pipeline import (  # noqa: E402
    apply_refinement,
    capture_provisional,
    conversation_turns,
    extract_requests,
    initial_graph,
)
from question_map import compact_transcript_delta  # noqa: E402
from render_question_map import render_graph  # noqa: E402


class PipelineTests(unittest.TestCase):
    def fixture_turns(self) -> list[dict]:
        fixture = ROOT / "tests" / "fixtures" / "two-turn-rollout.jsonl"
        compact = compact_transcript_delta(fixture.read_bytes())
        records = [json.loads(line) for line in compact.decode().splitlines()]
        return conversation_turns(records)

    def test_deterministic_capture_is_complete_and_idempotent(self) -> None:
        graph = initial_graph("session", "/tmp/task", Path("/tmp/task/outputs/live-question-map.html"))
        turns = self.fixture_turns()
        capture_provisional(graph, turns)
        first_ids = [item["id"] for item in graph["questions"]]
        capture_provisional(graph, turns)
        self.assertEqual(len(graph["questions"]), 3)
        self.assertEqual(first_ids, [item["id"] for item in graph["questions"]])
        self.assertEqual(graph["freshness"]["awaiting_refinement_count"], 3)

    def test_extractor_ignores_navigation_and_splits_requests(self) -> None:
        self.assertEqual(extract_requests("continue"), [])
        self.assertEqual(extract_requests("$question-map:start"), [])
        self.assertEqual(
            extract_requests("Explain tokenization. Compare tokens with words. What affects cost?"),
            ["Explain tokenization", "Compare tokens with words", "What affects cost?"],
        )

    def test_skill_link_prefix_preserves_following_main_question(self) -> None:
        prompt = (
            "[$question-map:start](/tmp/question-map/skills/start/SKILL.md) "
            "How does a residential solar-energy system power a home? Answer briefly."
        )
        self.assertEqual(
            extract_requests(prompt),
            ["How does a residential solar-energy system power a home?"],
        )
        turns = conversation_turns([
            {"role": "user", "turn_id": "turn-root", "text": prompt},
            {"role": "assistant", "text": "Solar panels generate electricity for the home."},
        ])
        self.assertEqual(len(turns), 1)
        graph = initial_graph("session", "/tmp/task", Path("/tmp/task/outputs/live-question-map.html"))
        capture_provisional(graph, turns)
        self.assertEqual(len(graph["questions"]), 1)
        self.assertEqual(
            graph["questions"][0]["original_text"],
            "How does a residential solar-energy system power a home?",
        )

    def test_stale_refinement_patch_preserves_newer_provisional_node(self) -> None:
        graph = initial_graph("session", "/tmp/task", Path("/tmp/task/outputs/live-question-map.html"))
        first = self.fixture_turns()[:1]
        capture_provisional(graph, first)
        old_ids = [item["id"] for item in graph["questions"]]
        capture_provisional(graph, self.fixture_turns()[1:])
        new_id = graph["questions"][-1]["id"]
        patch = {
            "question_updates": [{
                "id": old_ids[0], "label": "Token definition", "primary_parent_id": None,
                "status": "answered", "answer_summary": "A tokenizer-produced unit.",
                "remaining_gap": "", "aliases": [],
            }],
            "relationships": [],
        }
        apply_refinement(graph, patch, ["turn-001"], old_ids)
        self.assertIn(new_id, {item["id"] for item in graph["questions"]})
        self.assertEqual(graph["freshness"]["awaiting_refinement_count"], 1)

    def test_refinement_rejects_parent_cycles(self) -> None:
        graph = initial_graph("session", "/tmp/task", Path("/tmp/task/outputs/live-question-map.html"))
        turns = self.fixture_turns()
        capture_provisional(graph, turns)
        first, second = graph["questions"][:2]
        patch = {
            "question_updates": [
                {"id": first["id"], "primary_parent_id": second["id"]},
                {"id": second["id"], "primary_parent_id": first["id"]},
            ],
            "relationships": [],
        }
        apply_refinement(graph, patch, ["turn-001"], [first["id"], second["id"]])
        self.assertFalse(
            first["primary_parent_id"] == second["id"]
            and second["primary_parent_id"] == first["id"]
        )

    def test_breaks_down_relationship_is_parent_to_child(self) -> None:
        graph = initial_graph("session", "/tmp/task", Path("/tmp/task/outputs/live-question-map.html"))
        turns = self.fixture_turns()
        capture_provisional(graph, turns)
        parent, child = graph["questions"][:2]
        child["primary_parent_id"] = parent["id"]
        patch = {
            "question_updates": [],
            "relationships": [{
                "from_id": child["id"], "to_id": parent["id"],
                "type": "breaks_down", "evidence": "Reversed worker output.",
                "source_turn_id": "turn-001",
            }],
        }
        apply_refinement(graph, patch, ["turn-001"], [parent["id"], child["id"]])
        relation = graph["relationships"][0]
        self.assertEqual(relation["from_id"], parent["id"])
        self.assertEqual(relation["to_id"], child["id"])

    def test_renderer_server_renders_freshness_and_guarded_reload(self) -> None:
        graph = initial_graph("session", "/tmp/task", Path("/tmp/task/outputs/live-question-map.html"))
        turns = self.fixture_turns()
        capture_provisional(graph, turns)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "live-question-map.html"
            render_graph(graph, output)
            pending_html = output.read_text()
            self.assertIn("3 questions captured · 3 awaiting semantic refinement", pending_html)
            self.assertIn("if(awaiting&gt;0)", pending_html.replace(">", "&gt;"))
            apply_refinement(
                graph, {"question_updates": [], "relationships": []},
                [turn["turn_id"] for turn in turns],
                [qid for turn in turns for qid in turn["question_ids"]],
            )
            render_graph(graph, output)
            self.assertIn("3 questions captured · semantic refinement current", output.read_text())

    def test_semantic_worker_distinguishes_hierarchy_from_dependency(self) -> None:
        instructions = (ROOT / "workers" / "semantic-worker.md").read_text()
        self.assertIn("co-equal numbered or bulleted questions", instructions)
        self.assertIn("express prerequisite order with `depends_on`", instructions)


if __name__ == "__main__":
    unittest.main()
