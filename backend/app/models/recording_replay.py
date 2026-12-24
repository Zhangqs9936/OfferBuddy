from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, backref, mapped_column, relationship

from app.db import Base


class RecordingReplay(Base):
    __tablename__ = "recording_replays"

    id: Mapped[int] = mapped_column(primary_key=True)
    recording_id: Mapped[int] = mapped_column(ForeignKey("interview_recordings.id", ondelete="CASCADE"), unique=True, index=True)
    recording = relationship("InterviewRecording", backref=backref("replay", uselist=False, cascade="all, delete-orphan"))
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    audio_identity: Mapped[str] = mapped_column(String(64), default="")
    transcript_hash: Mapped[str] = mapped_column(String(64), default="")
    analysis_hash: Mapped[str] = mapped_column(String(64), default="")
    segments_json: Mapped[str] = mapped_column(Text, default="[]")
    links_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    __mapper_args__ = {"version_id_col": version}
