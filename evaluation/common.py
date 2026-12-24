import hashlib
import json
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)


def user_llm(user_id):
    """Use configured credentials in memory; no settings/keys copied to output."""
    from app.db import SessionLocal
    from app.services.mcp_minutes import _build_user_llm
    from app.services.llm.client import UsageSink
    with SessionLocal() as db:
        llm = _build_user_llm(db, user_id)
    llm._client = llm._client.with_options(timeout=90, max_retries=0)
    usage = []
    def record(*args):
        usage.append({"provider": args[0], "model": args[1], "input_tokens": args[2], "output_tokens": args[3], "cost_yuan": args[4]})
        with SessionLocal() as db:
            UsageSink(user_id, None, db, used_platform_key=llm._used_platform_key).record(*args)
            db.commit()
    llm.on_usage = record
    # Freeze the JSON layer's retry budget as well as the SDK's budget.
    original = llm.chat_json
    llm.chat_json = lambda system, user, **kwargs: original(system, user, max_retries=0)
    return llm, usage
