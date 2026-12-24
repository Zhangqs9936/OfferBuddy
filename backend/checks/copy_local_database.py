"""Copy a local DB into a new SQLite file for isolated extension acceptance.

Run inside the existing backend, with its existing DATABASE_URL/JWT_SECRET.
Never logs credentials and refuses to overwrite an existing database.
"""
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, select

from app import models  # noqa: F401
from app.db import Base, engine


destination = Path(sys.argv[1]).resolve()
if destination.exists():
    raise SystemExit("Destination exists; choose a new file instead of overwriting it")
target = create_engine(f"sqlite:///{destination}")
Base.metadata.create_all(target)
with engine.connect() as source, target.begin() as sink:
    existing = set(inspect(source).get_table_names())
    total = 0
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue
        rows = [dict(row) for row in source.execute(select(table)).mappings()]
        if rows:
            sink.execute(table.insert(), rows)
            total += len(rows)
print(f"Copied {total} rows into an isolated local database")
