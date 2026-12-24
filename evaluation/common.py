import hashlib
import json
import time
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


def attempted_json(llm, system, user, directory, validate):
    """At most three explicit attempts, each preserved; never rerun a valid result."""
    directory = Path(directory)
    for attempt in range(1, 4):
        path = directory / f"attempt-{attempt}.json"
        if path.exists():
            record = read(path)
        else:
            started = time.perf_counter()
            try:
                value = llm.chat_json(system, user)
                validate(value)
                record = {"attempt": attempt, "seconds": time.perf_counter() - started,
                    "status": "success", "result": value}
            except Exception as exc:
                record = {"attempt": attempt, "seconds": time.perf_counter() - started,
                    "status": "failed", "error_type": type(exc).__name__}
            write_new(path, record)
        if record["status"] == "success":
            validate(record["result"])
            return record["result"]
    raise RuntimeError("Three recorded attempts failed")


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
