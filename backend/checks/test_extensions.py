"""Isolated contract checks. Run: python -m unittest discover -s checks -v."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api import minutes, recording_replay as replay_api, retrieval_provenance as provenance_api
from app.db import Base, get_db
from app.models import InterviewRecording, InterviewSession, LLMUsage, RecordingReplay, Resume, User
from app.services.auth_service import create_token
from app.services.recording_replay import align_questions, make_link, validate_segments
from app.services.retrieval_provenance import build_provenance


SEGMENTS = [{"id": "s1", "start": 0, "end": 2, "text": "如何处理缓存失效？"},
            {"id": "s2", "start": 2, "end": 5, "text": "我会增加随机过期时间。"},
            {"id": "s3", "start": 5, "end": 8, "text": "再谈线程池。"}]
QA = [{"question": "缓存失效怎么办？", "candidate_answer_summary": "随机过期", "issues": ["未提互斥"]},
      {"question": "线程池如何配置？", "candidate_answer_summary": "按负载配置"}]


class Model:
    _used_platform_key = False
    def __init__(self, result):
        self.result = result
        self._client = self
        self.on_usage = None
    def with_options(self, **kwargs):
        return self
    def chat_json(self, *args, **kwargs):
        if self.on_usage:
            self.on_usage("custom", "test", 20, 5, 0)
        return self.result


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.release = {"output_sha256": {"nodes.jsonl": "n", "edges.jsonl": "e"}}
        self.state = {"retrieval_diagnostics": {"release": self.release,
            "selected": [{"graph_question_id": "q", "graph_channels": ["mg"], "graph_paths": [
                {"steps": [{"src_id": "c", "dst_id": "q", "relation": "TESTS"}]}]}]}}
        self.graph = SimpleNamespace(runtime_manifest=self.release, nodes={"q": {"name": "快照题目"}, "c": {"name": "缓存"}})

    def test_matching_snapshot_and_session_precedence(self):
        data = build_provenance(self.state, lambda: self.graph)
        self.assertEqual(data["questions"][0]["text_source"], "snapshot")
        self.assertEqual(data["questions"][0]["paths"][0]["steps"][0]["source"]["name"], "缓存")
        self.state["retrieved_questions"] = [{"question_id": "q", "question": "当时保存题面"}]
        self.assertEqual(build_provenance(self.state, lambda: self.graph)["questions"][0]["text_source"], "session")

    def test_mismatch_does_not_invent_names(self):
        self.graph.runtime_manifest = {"output_sha256": {"nodes.jsonl": "n", "edges.jsonl": "changed"}}
        data = build_provenance(self.state, lambda: self.graph)
        self.assertEqual(data["snapshot_status"], "mismatch")
        self.assertEqual(data["questions"][0]["text"], "")
        self.assertEqual(data["questions"][0]["paths"][0]["steps"][0]["source"]["name"], "c")

    def test_missing_snapshot_and_malformed_history(self):
        def missing():
            raise FileNotFoundError()
        self.assertEqual(build_provenance(self.state, missing)["snapshot_status"], "unavailable")
        for malformed in (None, [], "old", {"release": "old", "projects": 5, "selected": 1}):
            self.assertEqual(build_provenance({"retrieval_diagnostics": malformed})["questions"], [])


class AlignmentTests(unittest.TestCase):
    def test_segments_and_evidence_boundaries(self):
        for start, end in [(float("nan"), 2), (0, float("inf")), (3, 2), (-1, 2)]:
            with self.assertRaises(ValueError):
                validate_segments([{"start": start, "end": end, "text": "test"}])
        with self.assertRaises(ValueError):
            make_link(SEGMENTS, 0, "s2", "s1", source="manual")
        with self.assertRaises(ValueError):
            make_link(SEGMENTS, 0, "s1", "s1", source="automatic", evidence="随机过期")
        self.assertEqual(make_link(SEGMENTS, 0, "s1", "s2", source="automatic", evidence="随机过期")["end"], 5)

    def test_manual_protected_and_duplicate_rejected(self):
        qa = [{"qa_index": i, "question": item["question"], "answer_summary": ""} for i, item in enumerate(QA)]
        manual = make_link(SEGMENTS, 0, "s1", "s2", source="manual")
        result = align_questions(Model({"links": [{"qa_index": 1, "start_id": "s3", "end_id": "s3", "evidence": "线程池"}]}), qa, SEGMENTS, [manual])
        self.assertEqual(result[0], manual)
        for rows in ([{"qa_index": 0}] * 2, [{"qa_index": 99}], [{"qa_index": True}]):
            with self.assertRaises(ValueError):
                align_questions(Model({"links": rows}), qa, SEGMENTS, [])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{self.temp.name}/test.db", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            db.add_all([User(id=1, username="owner", password_hash="testhash"), User(id=2, username="other", password_hash="otherhash")])
            db.add(Resume(id=1, user_id=1, filename="test"))
            db.add(InterviewSession(id=1, user_id=1, resume_id=1, interview_mode="full", interview_type="project", state_json="{}"))
            db.add(InterviewRecording(id=1, user_id=1, title="检查", audio_filename="test.wav", transcript="原逐字稿", analysis_json=json.dumps({"qa_items": QA}), status="analyzed"))
            db.commit()
        self.audio = Path(self.temp.name) / "test.wav"
        self.audio.write_bytes(b"contract-fixture-only")
        self.patcher = patch.object(replay_api, "_recording_path", return_value=self.audio)
        self.patcher.start()
        app = FastAPI()
        app.include_router(minutes.router)
        app.include_router(replay_api.router)
        app.include_router(provenance_api.router)
        def db_dep():
            with self.factory() as db:
                yield db
        app.dependency_overrides[get_db] = db_dep
        self.client = TestClient(app)
        self.headers = {"Authorization": f"Bearer {create_token(1, 'testhash')}"}
        self.other = {"Authorization": f"Bearer {create_token(2, 'otherhash')}"}
        self.base = "/api/minutes/recordings/1/replay"

    def tearDown(self):
        self.client.close()
        self.patcher.stop()
        self.engine.dispose()
        self.temp.cleanup()

    def request(self, method, path="", **kwargs):
        if method in ("POST", "PUT", "DELETE"):
            revision = self.client.get(self.base, headers=self.headers).json()["source_revision"]
            if "json" in kwargs:
                kwargs["json"].setdefault("expected_revision", revision)
            if method == "DELETE" and "expected_revision=" not in path:
                path += f"&expected_revision={revision}"
        return self.client.request(method, self.base + path, headers=self.headers, **kwargs)

    def transcribe(self):
        with patch.object(replay_api, "transcribe_segments", return_value=SEGMENTS):
            response = self.request("POST", "/transcribe", json={"expected_version": 0})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_authentication_and_ownership(self):
        for route in (self.base, "/api/interview/session/1/retrieval"):
            self.assertEqual(self.client.get(route).status_code, 401)
            self.assertEqual(self.client.get(route, headers=self.other).status_code, 404)
            self.assertEqual(self.client.get(route, headers=self.headers).status_code, 200)
        for method, suffix, body in [("POST", "/transcribe", {"expected_version": 0}), ("POST", "/align", {"expected_version": 0}),
                                      ("PUT", "/links/0", {"expected_version": 0, "start_id": "s1", "end_id": "s2"}), ("DELETE", "/links/0?expected_version=0", None)]:
            if body:
                body["expected_revision"] = "0" * 64
            else:
                suffix += "&expected_revision=" + "0" * 64
            self.assertEqual(self.client.request(method, self.base + suffix, headers=self.other, **({"json": body} if body else {})).status_code, 404)

    def test_manual_version_reset_and_original_unchanged(self):
        data = self.transcribe()
        payload = {"expected_version": data["version"], "start_id": "s1", "end_id": "s2"}
        saved = self.request("PUT", "/links/0", json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["links"][0]["end"], 5)
        self.assertEqual(self.request("PUT", "/links/0", json=payload).status_code, 409)
        reset = self.request("DELETE", f'/links/0?expected_version={saved.json()["version"]}')
        self.assertEqual(reset.json()["links"], [])
        with self.factory() as db:
            rec = db.get(InterviewRecording, 1)
            self.assertEqual((rec.transcript, json.loads(rec.analysis_json)["qa_items"], rec.status), ("原逐字稿", QA, "analyzed"))

    def test_failure_preserves_data_and_stale_mapping_hidden(self):
        data = self.transcribe()
        data = self.request("PUT", "/links/0", json={"expected_version": data["version"], "start_id": "s1", "end_id": "s2"}).json()
        with patch.object(replay_api, "transcribe_segments", side_effect=RuntimeError("offline")):
            self.assertEqual(self.request("POST", "/transcribe", json={"expected_version": data["version"]}).status_code, 502)
        self.assertEqual(self.request("GET").json()["links"], data["links"])
        with self.factory() as db:
            db.get(InterviewRecording, 1).transcript = "改过的稿件"
            db.commit()
        stale = self.request("GET").json()
        self.assertTrue(stale["stale"])
        self.assertFalse(stale["audio_changed"])
        self.assertEqual(stale["links"], [])
        self.audio.write_bytes(b"changed-file")
        self.assertTrue(self.request("GET").json()["audio_changed"])
        self.assertEqual(self.request("PUT", "/links/0", json={"expected_version": data["version"], "start_id": "s1", "end_id": "s2"}).status_code, 422)

    def test_alignment_protects_manual_and_records_rejected_usage(self):
        data = self.transcribe()
        data = self.request("PUT", "/links/0", json={"expected_version": data["version"], "start_id": "s1", "end_id": "s2"}).json()
        with patch.object(replay_api, "_build_user_llm", return_value=Model({"links": [{"qa_index": 1, "start_id": "s3", "end_id": "s3", "evidence": "线程池"}]})):
            response = self.request("POST", "/align", json={"expected_version": data["version"]})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual([item["source"] for item in data["links"]], ["manual", "automatic"])
        with patch.object(replay_api, "_build_user_llm", return_value=Model({"links": [{"qa_index": 1, "start_id": "unknown", "end_id": "s3", "evidence": "线程池"}]})):
            self.assertEqual(self.request("POST", "/align", json={"expected_version": data["version"]}).status_code, 502)
        self.assertEqual(self.request("GET").json()["links"], data["links"])
        with self.factory() as db:
            self.assertEqual(len(db.scalars(select(LLMUsage)).all()), 2)

    def test_original_delete_cascades_replay(self):
        self.transcribe()
        # Use the existing endpoint with its real path helper for the fixture.
        with patch.object(minutes, "_recording_path", return_value=self.audio):
            response = self.client.delete("/api/minutes/recordings/1", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        with self.factory() as db:
            self.assertIsNone(db.get(InterviewRecording, 1))
            self.assertEqual(db.scalars(select(RecordingReplay)).all(), [])

    def test_old_browser_cannot_attach_to_changed_questions(self):
        data = self.transcribe()
        with self.factory() as db:
            db.get(InterviewRecording, 1).analysis_json = json.dumps({"qa_items": list(reversed(QA))})
            db.commit()
        response = self.request("PUT", "/links/0", json={"expected_version": data["version"],
            "expected_revision": data["source_revision"], "start_id": "s1", "end_id": "s2"})
        self.assertEqual(response.status_code, 409, response.text)
        refreshed = self.request("GET").json()
        self.assertNotEqual(refreshed["source_revision"], data["source_revision"])
        self.assertTrue(refreshed["stale"])

    def test_transcription_rechecks_source_after_long_work(self):
        def changing_transcript(*args):
            with self.factory() as db:
                db.get(InterviewRecording, 1).transcript = "转写期间已修改"
                db.commit()
            return SEGMENTS
        with patch.object(replay_api, "transcribe_segments", side_effect=changing_transcript):
            response = self.request("POST", "/transcribe", json={"expected_version": 0})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.request("GET").json()["version"], 0)

    def test_no_audio_preserves_text_review(self):
        with self.factory() as db:
            db.get(InterviewRecording, 1).audio_filename = ""
            db.commit()
        self.assertFalse(self.request("GET").json()["has_audio"])
        self.assertEqual(self.request("POST", "/transcribe", json={"expected_version": 0}).status_code, 422)
        original = self.client.get("/api/minutes/recordings/1", headers=self.headers)
        self.assertEqual(original.status_code, 200)
        self.assertEqual(original.json()["transcript"], "原逐字稿")

    def test_database_rejects_two_writers_from_same_version(self):
        self.transcribe()
        from sqlalchemy.orm.exc import StaleDataError
        with self.factory() as first, self.factory() as second:
            a = first.scalar(select(RecordingReplay))
            b = second.scalar(select(RecordingReplay))
            a.links_json = '[{"qa_index":0}]'
            first.commit()
            b.links_json = '[{"qa_index":1}]'
            with self.assertRaises(StaleDataError):
                second.commit()


if __name__ == "__main__":
    unittest.main()
