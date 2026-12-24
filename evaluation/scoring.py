"""Fail closed on incomplete labels; pooled recall is never full-corpus recall."""
import argparse
import math
from pathlib import Path
from statistics import mean

from evaluation.common import digest, read, write_new


def metrics(ranking, grades, k):
    relevant = {qid for qid, grade in grades.items() if grade == 2}
    top = ranking[:k]
    dcg = sum((2 ** grades[qid] - 1) / math.log2(index + 2) for index, qid in enumerate(top))
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2 ** grade - 1) / math.log2(index + 2) for index, grade in enumerate(ideal))
    hits = len(set(top) & relevant)
    return {f"precision@{k}": hits / k,
        f"pooled_recall@{k}": hits / len(relevant) if relevant else None,
        f"pooled_ndcg@{k}": dcg / idcg if idcg else None}


def score(run, labels, out):
    run, labels = Path(run), Path(labels)
    audit = read(run / "audit.json")
    queries = {q["query_id"]: q for q in read(run / "queries.json")}
    manifest = read(run / "manifest.json")
    if digest(list(queries.values())) != manifest["query_hash"]:
        raise ValueError("Frozen query set changed")
    per_query, reviews = [], []
    for qid, entry in audit["queries"].items():
        annotation = read(labels / f"{qid}.json")
        packet = read(run / "packets" / f"{qid}.json")
        if digest(packet) != entry["packet_hash"]:
            raise ValueError("Frozen candidate packet changed")
        if annotation["packet_hash"] != entry["packet_hash"] or annotation.get("errors"):
            raise ValueError(f"Changed/incomplete labels for {qid}")
        rows = annotation["labels"]
        expected = set(entry["mapping"])
        if len(rows) != len(expected) or {r["candidate_id"] for r in rows} != expected:
            raise ValueError(f"All pool items must be labelled exactly once: {qid}")
        if any(type(r.get("grade")) is not int or r["grade"] not in (0, 1, 2) for r in rows):
            raise ValueError("Invalid relevance grade")
        if annotation.get("human_reviewed") is True:
            if not annotation.get("reviewer") or not annotation.get("review_notes"):
                raise ValueError("Human review requires reviewer and notes")
        reviews.append(annotation.get("human_reviewed") is True)
        grades = {entry["mapping"][r["candidate_id"]]: r["grade"] for r in rows}
        result = read(run / "runs" / f"{qid}.json")
        if result.get("graph_error"):
            raise ValueError(f"Retrieval failed: {qid}; retain failure and report separately")
        if any(project.get("rerank_status") == "rules_fallback" for project in result.get("graph_diagnostics", [])):
            raise ValueError(f"Rerank fell back: {qid}; cannot mix with successful LLM-rerank runs")
        for method in ("graph", "vector"):
            if len(set(result[method])) != len(result[method]) or any(q not in grades for q in result[method]):
                raise ValueError("Ranking must contain unique, labelled corpus IDs")
            row = {"query_id": qid, "project_id": queries[qid]["project_id"], "method": method}
            for k in (5, 10):
                row.update(metrics(result[method], grades, k))
            per_query.append(row)
    # Average within each project first; three query variants are not three independent projects.
    summary = {}
    for method in ("graph", "vector"):
        projects = sorted({r["project_id"] for r in per_query})
        summary[method] = {}
        for key in metrics([], {"q": 2}, 10) | metrics([], {"q": 2}, 5):
            project_values = []
            for project in projects:
                values = [r[key] for r in per_query if r["method"] == method and r["project_id"] == project and r[key] is not None]
                if values:
                    project_values.append(mean(values))
            summary[method][key] = mean(project_values) if project_values else None
    result = {"status": "human_reviewed_pooled_evaluation" if all(reviews) else "model_assisted_unreviewed_provisional",
        "queries": len(queries), "projects": len({q["project_id"] for q in queries.values()}),
        "summary": summary, "per_query": per_query,
        "limits": ["Pooled labels, not exhaustive corpus qrels", "Synthetic projects, not human resume population",
                   "Do not report corpus Recall@K or unqualified resume improvement from these results"]}
    write_new(out, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--labels", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    print(score(args.run, args.labels, args.out)["summary"])
