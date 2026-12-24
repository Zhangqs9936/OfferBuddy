"""Acceptance against an isolated local database copied by copy_local_database.

Requires EXTENSION_ACCEPTANCE=1. Creates clearly named acceptance fixtures only.
Uses the existing user's configured model without logging its credentials.
"""
import json
import os
import shutil
import time
from pathlib import Path

import httpx
from sqlalchemy import select

from app.db import SessionLocal
from app.models import InterviewRecording, InterviewSession, LLMUsage, Resume, User
from app.services.auth_service import create_token, hash_password
from app.api.minutes import _recording_path


if os.environ.get("EXTENSION_ACCEPTANCE") != "1" or "extensions-verified.db" not in os.environ.get("DATABASE_URL", ""):
    raise SystemExit("This check requires the isolated extensions-verified.db and EXTENSION_ACCEPTANCE=1")

with SessionLocal() as db:
    user = db.scalar(select(User).where(User.username == "zqs12345"))
    if not user:
        raise SystemExit("Copied local test user missing")
    token = create_token(user.id, user.password_hash)
    rec = db.scalar(select(InterviewRecording).where(InterviewRecording.user_id == user.id, InterviewRecording.title == "公开语音样本 · 回放链路验收（非面试）"))
    if rec is None:
        qa = [{"question": "What does the speaker ask fellow Americans to do?", "topic": "公开语音验收",
               "candidate_answer_summary": "Ask what you can do for your country.", "issues": ["公开演讲片段，仅用于软件验证。"],
               "better_answer": "Ask not what your country can do for you; ask what you can do for your country."},
              {"question": "How does the speaker address Americans at the start?", "topic": "公开语音验收",
               "candidate_answer_summary": "And so, my fellow Americans.", "issues": [], "better_answer": "My fellow Americans."}]
        rec = InterviewRecording(user_id=user.id, title="公开语音样本 · 回放链路验收（非面试）", source="audio_upload",
            audio_filename="extension-jfk.flac", audio_mime="audio/flac", duration_seconds=11,
            transcript="And so, my fellow Americans, ask not what your country can do for you; ask what you can do for your country.",
            analysis_json=json.dumps({"qa_items": qa}, ensure_ascii=False), status="analyzed")
        db.add(rec)
        db.commit()
    record_id = rec.id
    audio = _recording_path(user.id, rec.audio_filename)
    audio.parent.mkdir(parents=True, exist_ok=True)
    if not audio.exists():
        shutil.copyfile("/app/data/replay-jfk.flac", audio)
    before = (rec.transcript, rec.analysis_json, rec.status)
    usage_before = len(db.scalars(select(LLMUsage)).all())

headers = {"Authorization": f"Bearer {token}"}
evidence = {}
with httpx.Client(base_url="http://127.0.0.1:8001", headers=headers, timeout=180) as client:
    def call(method, path, **kwargs):
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()
    provenance = call("GET", "/api/interview/session/1/retrieval")
    assert provenance["snapshot_status"] == "matched"
    assert len(provenance["questions"]) == 16
    assert all(q["text"] for q in provenance["questions"])
    evidence["provenance"] = {"snapshot_status": provenance["snapshot_status"], "questions": len(provenance["questions"]),
                              "projects": len(provenance["projects"]), "text_sources": sorted({q["text_source"] for q in provenance["questions"]})}
    base = f"/api/minutes/recordings/{record_id}/replay"
    data = call("GET", base)
    started = time.perf_counter()
    data = call("POST", base + "/transcribe", json={"expected_version": data["version"], "expected_revision": data["source_revision"]})
    evidence["transcription_seconds"] = round(time.perf_counter() - started, 3)
    assert data["segments"] and all(0 <= s["start"] < s["end"] <= 12 for s in data["segments"])
    evidence["segments"] = data["segments"]
    started = time.perf_counter()
    data = call("POST", base + "/align", json={"expected_version": data["version"], "expected_revision": data["source_revision"]})
    evidence["alignment_seconds"] = round(time.perf_counter() - started, 3)
    assert len(data["links"]) == 2, data
    evidence["automatic_links"] = data["links"]
    first = data["links"][0]
    data = call("PUT", base + "/links/0", json={"expected_version": data["version"], "expected_revision": data["source_revision"], "start_id": first["start_id"], "end_id": first["end_id"]})
    assert data["links"][0]["source"] == "manual"
    evidence["manual_saved"] = True
    response = client.put(base + "/links/0", json={"expected_version": data["version"] - 1, "expected_revision": data["source_revision"], "start_id": first["start_id"], "end_id": first["end_id"]})
    assert response.status_code == 409
    evidence["conflict_status"] = response.status_code
    audio_response = client.get(f"/api/minutes/recordings/{record_id}/audio")
    assert audio_response.status_code == 200 and len(audio_response.content) > 100000
    evidence["audio_bytes"] = len(audio_response.content)
    for path in ("/api/interview/session/1", "/api/interview/session/1/report", "/api/minutes/recordings/1", "/api/interview/history"):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    for fmt in ("pdf", "docx"):
        response = client.get("/api/interview/session/1/report/export", params={"format": fmt})
        assert response.status_code == 200 and len(response.content) > 1000, response.text[:300]
    evidence["original_read_exports"] = "session, report, history, text-review, PDF and DOCX passed"

with SessionLocal() as db:
    rec = db.get(InterviewRecording, record_id)
    assert before == (rec.transcript, rec.analysis_json, rec.status)
    evidence["original_record_unchanged"] = True
    usage = db.scalars(select(LLMUsage).order_by(LLMUsage.id)).all()[usage_before:]
    evidence["usage"] = [{"model": row.model, "input": row.input_tokens, "output": row.output_tokens} for row in usage]
    # A dedicated UI account, with no model key, for browser acceptance.
    visitor = db.scalar(select(User).where(User.username == "extension-review"))
    if visitor is None:
        visitor = User(username="extension-review", password_hash=hash_password("ExtensionReview!2026"), platform_quota=0)
        db.add(visitor)
        db.flush()
        resume = Resume(user_id=visitor.id, filename="验收副本", raw_text="验收副本")
        db.add(resume)
        db.flush()
        original = db.get(InterviewSession, 1)
        session = InterviewSession(user_id=visitor.id, resume_id=resume.id, interview_mode=original.interview_mode,
            interview_type=original.interview_type, status=original.status, state_json=original.state_json)
        db.add(session)
        clone = InterviewRecording(user_id=visitor.id, title=rec.title, source=rec.source, audio_filename=rec.audio_filename,
            audio_mime=rec.audio_mime, transcript=rec.transcript, analysis_json=rec.analysis_json, status=rec.status)
        db.add(clone)
        db.flush()
        from app.models import RecordingReplay
        from app.services.recording_replay import audio_identity
        target = _recording_path(visitor.id, clone.audio_filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(audio, target)
        row = db.scalar(select(RecordingReplay).where(RecordingReplay.recording_id == record_id))
        db.add(RecordingReplay(recording_id=clone.id, audio_identity=audio_identity(clone, target),
            transcript_hash=row.transcript_hash, analysis_hash=row.analysis_hash, segments_json=row.segments_json, links_json=row.links_json))
        db.commit()
        evidence["browser_fixture"] = {"session_id": session.id, "recording_id": clone.id}
    evidence["recording_id"] = record_id

path = Path("/app/data/extensions-acceptance.json")
path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(evidence, ensure_ascii=False, indent=2))
