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
    def test_source_report_requires_full_confirmation_and_preserves_outputs(self):
        from evaluation.tg_source_report import report, wilson
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_new(root / "development/manifest.json", {"cases": 2, "scope": "development"})
            with self.assertRaisesRegex(ValueError, "full confirmation"):
                report(root / "development", root / "report")
            self.assertFalse((root / "report").exists())
            (root / "report").mkdir()
            with self.assertRaises(FileExistsError):
                report(root / "development", root / "report")
        self.assertIsNone(wilson(0, 0))
        lower, upper = wilson(0, 11)
        self.assertAlmostEqual(lower, 0)
        self.assertGreater(upper, .25)

    def test_source_validation_freezes_all_new_answers_and_source_events(self):
        from evaluation.tg_source_validation import ANSWERS, freeze
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_new(root / "source/history.json", {"nodes": {}})
            for index in range(1, 25):
                write_new(root / f"source/events/test-project-{index:02d}.json",
                    {"session": {"stratum": "same_project" if index%2 else "transfer_project", "answer": "old"}})
            cases = freeze(root / "source", root / "out")
            self.assertEqual(len(cases), 24)
            self.assertEqual([r["answer"] for r in cases], ANSWERS)
            self.assertEqual(cases, freeze(root / "source", root / "out"))
            write_new(root / "changed/history.json", {"nodes": {}})
            # Identity includes source path and immutable source-event hashes.
            with self.assertRaises(FileNotFoundError):
                freeze(root / "changed", root / "out")

    def test_report_rejects_tg_test_history_contamination(self):
        from evaluation.report import validate_tg
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case = {"session_id": "test-1", "phase": "evaluation"}
            history = {"nodes": {"old": {}}}
            write_new(root / "prepared-v1/tg_sessions.json", [case])
            write_new(root / "tg-full-v1/history.json", history)
            write_new(root / "tg-full-v1/summary.json", {"history_hash": digest(history)})
            record = {"session": case, "status": "success",
                "existing_ids_before_current_generation": ["old", "earlier-test-node"]}
            with self.assertRaisesRegex(ValueError, "frozen history"):
                validate_tg(root, [record], {"summary": {}})

    def test_latency_pairs_exclude_failed_and_warmup(self):
        from evaluation.latency import paired_summary
        good = {"pair_id": "good", "input_id": "a", "modes": {"serial": {"status": "success", "seconds": 10},
            "parallel": {"status": "success", "seconds": 6}}}
        bad = {"pair_id": "bad", "input_id": "b", "modes": {"serial": {"status": "failed", "seconds": 90},
            "parallel": {"status": "success", "seconds": 5}}}
        summary = paired_summary([good, bad, {**good, "warmup": True}])
        self.assertEqual(summary["planned_pairs"], 2)
        self.assertEqual(summary["valid_pairs"], 1)
        self.assertEqual(summary["failed_pairs"], 1)
        self.assertAlmostEqual(summary["reduction_fraction"], .4)

    def test_recorded_model_retries_keep_failure_and_replay_success(self):
        from evaluation.recorded_model import RecordedModel
        class Fake:
            provider, model = "test", "fixture"
            calls = 0
            def chat_json(self, system, user):
                self.calls += 1
                if self.calls == 1:
                    raise ConnectionError("test-only")
                return {"result": "recorded"}
        with tempfile.TemporaryDirectory() as temp:
            fake = Fake()
            adapter = RecordedModel(fake, temp)
            self.assertEqual(adapter.chat_json("system", "user"), {"result": "recorded"})
            self.assertEqual(adapter.chat_json("system", "user"), {"result": "recorded"})
            self.assertEqual(fake.calls, 2)
            records = [read(p) for p in Path(temp).glob("*/attempt-*.json")]
            self.assertEqual(sorted(r["status"] for r in records), ["failed", "success"])

    def test_ai_review_rejects_missing_or_invalid_grades(self):
        from evaluation.ai_review import validate_labels
        for value in ({"labels": []}, {"labels": [{"candidate_id": "c", "grade": True, "reason": "x"}]},
                      {"labels": [{"candidate_id": "c", "grade": 3, "reason": "x"}]}):
            with self.assertRaises(ValueError):
                validate_labels(value, {"c"})

    def test_retrieval_failure_is_not_dropped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet_hash = digest({})
            write_new(root / "run/audit.json", {"queries": {"q": {"mapping": {"c1": "a"}, "packet_hash": packet_hash}}})
            write_new(root / "run/queries.json", [{"query_id": "q", "project_id": "p"}])
            write_new(root / "run/manifest.json", {"query_hash": digest(read(root / "run/queries.json"))})
            write_new(root / "run/packets/q.json", {})
            write_new(root / "run/runs/q.json", {"graph": [], "vector": ["a"], "graph_error": "ConnectionError"})
            write_new(root / "labels/q.json", {"packet_hash": packet_hash,
                "labels": [{"candidate_id": "c1", "grade": 2}], "human_reviewed": False})
            result = score(root / "run", root / "labels", root / "result.json")
            self.assertEqual(result["queries"], 1)
            self.assertEqual(result["failed_graph_queries"], ["q"])
            self.assertEqual(result["summary"]["graph"]["precision@10"], 0)
            self.assertEqual(result["summary"]["vector"]["precision@10"], .1)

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
