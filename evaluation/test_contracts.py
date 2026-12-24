import json
import tempfile
import unittest
from pathlib import Path

from evaluation.cases import build_cases
from evaluation.common import digest, read, write_new
from evaluation.prepare import prepare
from evaluation.scoring import metrics, score
from evaluation.tg import outcome


class EvaluationContracts(unittest.TestCase):
    def test_project_groups_and_order(self):
        queries, sessions = build_cases()
        self.assertEqual(len(queries), 72)
        self.assertEqual(len({q["project_id"] for q in queries}), 24)
        dev = {q["family"] for q in queries if q["split"] == "dev"}
        test = {q["family"] for q in queries if q["split"] == "test"}
        self.assertFalse(dev & test)
        self.assertTrue(all(s["phase"] == "history" for s in sessions[:12]))
        self.assertTrue(all(s["phase"] == "evaluation" for s in sessions[12:]))
        self.assertEqual(sum(s.get("stratum") == "transfer_project" for s in sessions), 12)

    def test_prepared_outputs_immutable(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "cases"
            manifest = prepare(target)
            self.assertEqual(manifest["evaluation_sessions"], 24)
            with self.assertRaises(FileExistsError):
                prepare(target)

    def test_metrics_rank_and_denominator(self):
        grades = {"a": 2, "b": 2, "c": 1, "d": 0}
        result = metrics(["a", "d"], grades, 2)
        self.assertEqual(result["precision@2"], 0.5)
        self.assertEqual(result["pooled_recall@2"], 0.5)
        self.assertAlmostEqual(result["pooled_ndcg@2"], 3 / (3 + 3 / 1.584962500721156))
        self.assertIsNone(metrics(["d"], {"d": 0}, 5)["pooled_recall@5"])

    def test_displayed_or_current_nodes_not_reuse(self):
        base = {"source": "chain", "chain_triggered": True, "chain_node_id": "old", "applied": False}
        self.assertFalse(outcome(base, {"old"})["historical_reuse"])
        base["applied"] = True
        self.assertTrue(outcome(base, {"old"})["historical_reuse"])
        base["chain_node_id"] = "current#node-1"
        self.assertFalse(outcome(base, {"old"})["historical_reuse"])
        base.update(chain_node_id="old", source="free")
        self.assertFalse(outcome(base, {"old"})["historical_reuse"])

    def test_incomplete_labels_cannot_generate_score(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet_hash = digest({})
            write_new(root / "run/audit.json", {"queries": {"q": {"mapping": {"c1": "a", "c2": "b"}, "packet_hash": packet_hash}}})
            write_new(root / "run/queries.json", [{"query_id": "q", "project_id": "p"}])
            write_new(root / "run/manifest.json", {"query_hash": digest(read(root / "run/queries.json"))})
            write_new(root / "run/packets/q.json", {})
            write_new(root / "labels/q.json", {"packet_hash": packet_hash, "labels": [{"candidate_id": "c1", "grade": 2}]})
            with self.assertRaises(ValueError):
                score(root / "run", root / "labels", root / "invalid.json")
            self.assertFalse((root / "invalid.json").exists())

    def test_model_labels_are_always_provisional(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet_hash = digest({})
            write_new(root / "run/audit.json", {"queries": {"q": {"mapping": {"c1": "a"}, "packet_hash": packet_hash}}})
            write_new(root / "run/queries.json", [{"query_id": "q", "project_id": "p"}])
            write_new(root / "run/manifest.json", {"query_hash": digest(read(root / "run/queries.json"))})
            write_new(root / "run/packets/q.json", {})
            write_new(root / "run/runs/q.json", {"graph": ["a"], "vector": ["a"], "graph_error": None})
            write_new(root / "labels/q.json", {"packet_hash": packet_hash, "labels": [{"candidate_id": "c1", "grade": 2}], "human_reviewed": False})
            result = score(root / "run", root / "labels", root / "result.json")
            self.assertEqual(result["status"], "model_assisted_unreviewed_provisional")
            self.assertNotIn("recall@10", result["summary"]["graph"])

    def test_review_does_not_auto_approve(self):
        from evaluation.review import export, import_review
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet = {"project": {"name": "test"}, "focus": "test", "relevance_scope": "test",
                "candidates": [{"candidate_id": "c1", "question": "test?"}]}
            write_new(root / "run/packets/q.json", packet)
            write_new(root / "run/audit.json", {"queries": {"q": {"mapping": {"c1": "a"}, "packet_hash": digest(packet)}}})
            export(root / "run", None, root / "review.csv")
            with self.assertRaises(ValueError):
                import_review(root / "run", root / "review.csv", root / "labels", "reviewer", "notes")
            self.assertFalse((root / "labels").exists())

    def test_review_preserves_question_identity(self):
        import csv
        from evaluation.review import export, import_review
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet = {"project": {"name": "test"}, "focus": "test", "relevance_scope": "test",
                "candidates": [{"candidate_id": "c1", "question": "test?"}]}
            write_new(root / "run/packets/q.json", packet)
            write_new(root / "run/audit.json", {"queries": {"q": {"mapping": {"c1": "a"}, "packet_hash": digest(packet)}}})
            export(root / "run", None, root / "review.csv")
            with (root / "review.csv").open(newline="", encoding="utf-8-sig") as handle:
                row = next(csv.DictReader(handle))
            row.update(grade="2", reason="Contract test fixture; no real human labels", reviewed="yes")
            for filename, question in (("valid.csv", "test?"), ("invalid.csv", "changed question")):
                row["question"] = question
                with (root / filename).open("x", newline="", encoding="utf-8-sig") as handle:
                    writer = csv.DictWriter(handle, fieldnames=list(row))
                    writer.writeheader()
                    writer.writerow(row)
            import_review(root / "run", root / "valid.csv", root / "labels", "test fixture", "test fixture")
            self.assertTrue(read(root / "labels/q.json")["human_reviewed"])
            with self.assertRaises(ValueError):
                import_review(root / "run", root / "invalid.csv", root / "bad-labels", "test fixture", "test fixture")
            self.assertFalse((root / "bad-labels").exists())


if __name__ == "__main__":
    unittest.main()
