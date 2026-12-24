"""Opt-in replay endpoints; never write original transcripts or analysis."""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import get_current_user
from app.api.minutes import _recording_path, _user_recording_or_404
from app.db import get_db
from app.models import User
from app.models.recording_replay import RecordingReplay
from app.services import recording_replay as service
from app.services.llm.client import UsageSink
from app.services.mcp_minutes import _build_user_llm
from app.services.timed_transcription import transcribe_segments

router = APIRouter(prefix="/api/minutes/recordings", tags=["recording-replay"])
logger = logging.getLogger(__name__)


class VersionIn(BaseModel):
    expected_version: int = Field(ge=0)
    expected_revision: str = Field(min_length=64, max_length=64)


class LinkIn(VersionIn):
    start_id: str = Field(min_length=1, max_length=32)
    end_id: str = Field(min_length=1, max_length=32)


def row_for(db, recording_id):
    return db.scalar(select(RecordingReplay).where(RecordingReplay.recording_id == recording_id))


def identity(rec):
    return service.audio_identity(rec, _recording_path(rec.user_id, rec.audio_filename))


def source_revision(rec):
    return service.fingerprint(json.dumps([identity(rec), rec.transcript or "", rec.analysis_json or ""], ensure_ascii=False))


def assert_source(rec, expected):
    if source_revision(rec) != expected:
        raise HTTPException(409, "原录音或复盘已变化，请刷新后重试")


def view(rec, row):
    audio = identity(rec)
    stale = bool(row and (row.audio_identity != audio or row.transcript_hash != service.fingerprint(rec.transcript)
                         or row.analysis_hash != service.fingerprint(rec.analysis_json)))
    return {"recording_id": rec.id, "title": rec.title, "has_audio": bool(audio), "audio_revision": audio,
            "version": row.version if row else 0, "source_revision": source_revision(rec), "stale": stale,
            "audio_changed": bool(row and row.audio_identity != audio),
            "segments": service.parse_list(row.segments_json) if row else [],
            "links": [] if stale or row is None else service.parse_list(row.links_json),
            "questions": service.questions(rec)}


def assert_version(row, expected):
    if (row.version if row else 0) != expected:
        raise HTTPException(409, "回放数据已变化，请刷新后重试")


def commit(db):
    try:
        db.commit()
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise HTTPException(409, "回放数据已变化，请刷新后重试") from None


@router.get("/{recording_id}/replay")
def get_replay(recording_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _user_recording_or_404(db, user.id, recording_id)
    return view(rec, row_for(db, recording_id))


@router.post("/{recording_id}/replay/transcribe")
def timed_transcribe(recording_id: int, payload: VersionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _user_recording_or_404(db, user.id, recording_id)
    assert_source(rec, payload.expected_revision)
    row = row_for(db, recording_id)
    assert_version(row, payload.expected_version)
    audio, transcript_hash, analysis_hash = identity(rec), service.fingerprint(rec.transcript), service.fingerprint(rec.analysis_json)
    if not audio:
        raise HTTPException(422, "该记录没有可读取的音频，仅支持文本复盘")
    path, hint = _recording_path(user.id, rec.audio_filename), f"技术面试：{rec.target_role} {rec.title}"
    db.rollback()  # No database transaction is held while speech recognition runs.
    try:
        segments = service.validate_segments(transcribe_segments(path, hint))
    except Exception as exc:
        logger.warning("timed transcription failed recording=%s error_type=%s", recording_id, type(exc).__name__)
        raise HTTPException(502, "时间转写失败，请检查音频与语音模型后重试；原复盘保持不变") from None
    rec = _user_recording_or_404(db, user.id, recording_id)
    row = row_for(db, recording_id)
    assert_version(row, payload.expected_version)
    if (audio, transcript_hash, analysis_hash) != (identity(rec), service.fingerprint(rec.transcript), service.fingerprint(rec.analysis_json)):
        raise HTTPException(409, "原录音或复盘已变化，请刷新后重新生成")
    if row is None:
        row = RecordingReplay(recording_id=recording_id)
        db.add(row)
    row.audio_identity, row.transcript_hash, row.analysis_hash = audio, transcript_hash, analysis_hash
    row.segments_json, row.links_json = json.dumps(segments, ensure_ascii=False), "[]"
    commit(db)
    return view(rec, row)


@router.post("/{recording_id}/replay/align")
def align(recording_id: int, payload: VersionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _user_recording_or_404(db, user.id, recording_id)
    assert_source(rec, payload.expected_revision)
    row = row_for(db, recording_id)
    assert_version(row, payload.expected_version)
    if row is None or not row.segments_json or not identity(rec) or row.audio_identity != identity(rec):
        raise HTTPException(422, "请先生成当前音频的时间片段")
    qa, segments = service.questions(rec), service.parse_list(row.segments_json)
    if not qa or not segments:
        raise HTTPException(422, "需要已生成的逐题复盘和时间片段")
    original = (identity(rec), service.fingerprint(rec.transcript), service.fingerprint(rec.analysis_json))
    manual = [] if view(rec, row)["stale"] else [link for link in service.parse_list(row.links_json) if link.get("source") == "manual"]
    llm = _build_user_llm(db, user.id)
    # Reuse the existing user's provider and usage table; do not expose credentials.
    llm._client = llm._client.with_options(timeout=90, max_retries=0)
    usage = []
    llm.on_usage = lambda *args: usage.append(args)
    db.rollback()
    try:
        links = service.align_questions(llm, qa, segments, manual)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("replay alignment rejected recording=%s error_type=%s", recording_id, type(exc).__name__)
        raise HTTPException(502, "自动定位失败或返回的片段依据无效；已有定位未被覆盖，可使用手动定位") from None
    finally:
        # Providers can charge even when their returned alignment is rejected.
        # Persist measured usage independently of the replay update.
        sink = UsageSink(user.id, None, db, used_platform_key=llm._used_platform_key)
        for args in usage:
            sink.record(*args)
        db.commit()
    rec = _user_recording_or_404(db, user.id, recording_id)
    row = row_for(db, recording_id)
    assert_version(row, payload.expected_version)
    if original != (identity(rec), service.fingerprint(rec.transcript), service.fingerprint(rec.analysis_json)):
        raise HTTPException(409, "复盘内容已变化，定位未保存，请刷新后重试")
    row.transcript_hash, row.analysis_hash = original[1:]
    row.links_json = json.dumps(links, ensure_ascii=False)
    commit(db)
    return view(rec, row)


@router.put("/{recording_id}/replay/links/{qa_index}")
def set_link(recording_id: int, qa_index: int, payload: LinkIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _user_recording_or_404(db, user.id, recording_id)
    assert_source(rec, payload.expected_revision)
    row = row_for(db, recording_id)
    assert_version(row, payload.expected_version)
    if row is None or not identity(rec) or row.audio_identity != identity(rec):
        raise HTTPException(422, "请先生成当前音频的时间片段")
    if qa_index not in {q["qa_index"] for q in service.questions(rec)}:
        raise HTTPException(422, "问题不存在，请刷新复盘")
    try:
        link = service.make_link(service.parse_list(row.segments_json), qa_index, payload.start_id, payload.end_id, source="manual")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    links = [] if view(rec, row)["stale"] else service.parse_list(row.links_json)
    row.links_json = json.dumps(sorted([item for item in links if item["qa_index"] != qa_index] + [link],
                                     key=lambda item: item["qa_index"]), ensure_ascii=False)
    row.transcript_hash, row.analysis_hash = service.fingerprint(rec.transcript), service.fingerprint(rec.analysis_json)
    commit(db)
    return view(rec, row)


@router.delete("/{recording_id}/replay/links/{qa_index}")
def reset_link(recording_id: int, qa_index: int, expected_version: int, expected_revision: str,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _user_recording_or_404(db, user.id, recording_id)
    assert_source(rec, expected_revision)
    row = row_for(db, recording_id)
    assert_version(row, expected_version)
    if row is None:
        raise HTTPException(404, "未生成回放数据")
    row.links_json = json.dumps([item for item in service.parse_list(row.links_json) if item["qa_index"] != qa_index], ensure_ascii=False)
    commit(db)
    return view(rec, row)
