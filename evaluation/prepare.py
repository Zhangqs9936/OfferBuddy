"""python -m evaluation.prepare --out /results/prepared"""
import argparse
from pathlib import Path

from evaluation.cases import build_cases
from evaluation.common import digest, write_new


def prepare(out):
    queries, sessions = build_cases()
    assert len(queries) == 72 and len({q["project_id"] for q in queries}) == 24
    assert len(sessions) == 36
    development = {q["family"] for q in queries if q["split"] == "dev"}
    testing = {q["family"] for q in queries if q["split"] == "test"}
    assert not development & testing
    destination = Path(out)
    if destination.exists():
        raise FileExistsError("Choose a new output directory; frozen data is never overwritten")
    write_new(destination / "queries.json", queries)
    write_new(destination / "tg_sessions.json", sessions)
    manifest = {"version": 1, "synthetic": True, "independent_projects": 24, "query_variants": 72,
        "development_projects": 8, "test_projects": 16, "history_sessions": 12,
        "evaluation_sessions": 24, "queries_sha256": digest(queries), "tg_sha256": digest(sessions),
        "metrics": {"k": [5, 10], "primary_retrieval": "pooled_nDCG@10",
                    "recall_name": "pooled_recall_only_until_exhaustive_labels",
                    "tg": "applied_preexisting_probe_followups / all_applied_followups"},
        "qrels_status": "unlabelled; corpus edges are never ground truth"}
    write_new(destination / "manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    print(prepare(args.out))
