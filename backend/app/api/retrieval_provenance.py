from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db
from app.models import InterviewSession, User
from app.services.retrieval_provenance import build_provenance, object_json

router = APIRouter(prefix="/api/interview", tags=["retrieval-provenance"])


@router.get("/session/{session_id}/retrieval")
def retrieval(session_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    session = db.get(InterviewSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(404, "会话不存在")
    return {"session_id": session.id, **build_provenance(object_json(session.state_json))}
