"""Export/import a blinded CSV for actual human review; never auto-approve labels."""
import argparse
import csv
import json
from pathlib import Path

from evaluation.common import digest, read, write_new


def export(run, labels, output):
    audit = read(Path(run) / "audit.json")
    with Path(output).open("x", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=["query_id", "candidate_id", "project", "focus", "scope", "question", "grade", "reason", "reviewed"])
        writer.writeheader()
        for qid, entry in audit["queries"].items():
            packet = read(Path(run) / "packets" / f"{qid}.json")
            if digest(packet) != entry["packet_hash"]:
                raise ValueError("Packet hash mismatch")
            annotation = read(Path(labels) / f"{qid}.json") if labels else {"labels": []}
            by_id = {r["candidate_id"]: r for r in annotation["labels"]}
            for candidate in packet["candidates"]:
                current = by_id.get(candidate["candidate_id"], {})
                writer.writerow({"query_id": qid, "candidate_id": candidate["candidate_id"],
                    "project": json.dumps(packet["project"], ensure_ascii=False), "focus": packet["focus"],
                    "scope": packet["relevance_scope"], "question": candidate["question"],
                    "grade": current.get("grade", ""), "reason": current.get("reason", ""), "reviewed": ""})


def import_review(run, file, out, reviewer, notes):
    if not reviewer.strip() or not notes.strip():
        raise ValueError("Reviewer identity and review notes required")
    audit = read(Path(run) / "audit.json")
    groups = {qid: {} for qid in audit["queries"]}
    packets = {}
    for qid, entry in audit["queries"].items():
        packet = read(Path(run) / "packets" / f"{qid}.json")
        if digest(packet) != entry["packet_hash"]:
            raise ValueError("Frozen packet changed")
        packets[qid] = packet
    with Path(file).open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            qid, cid = row["query_id"], row["candidate_id"]
            if qid not in groups or cid not in audit["queries"][qid]["mapping"] or cid in groups[qid]:
                raise ValueError("Unexpected or duplicate row")
            packet = packets[qid]
            expected_question = next(c["question"] for c in packet["candidates"] if c["candidate_id"] == cid)
            if (row["question"] != expected_question or row["focus"] != packet["focus"]
                or row["scope"] != packet["relevance_scope"]
                or row["project"] != json.dumps(packet["project"], ensure_ascii=False)):
                raise ValueError("Review text changed or IDs no longer match the frozen question")
            if row["reviewed"].strip().lower() != "yes":
                raise ValueError("Every candidate must be actually reviewed and marked yes")
            if row["grade"] not in ("0", "1", "2") or not row["reason"].strip():
                raise ValueError("Every candidate needs grade 0/1/2 and reason")
            groups[qid][cid] = {"candidate_id": cid, "grade": int(row["grade"]), "reason": row["reason"]}
    for qid, rows in groups.items():
        if set(rows) != set(audit["queries"][qid]["mapping"]):
            raise ValueError(f"Missing candidates: {qid}")
    if Path(out).exists():
        raise FileExistsError("Choose a new reviewed-label directory")
    for qid, rows in groups.items():
        write_new(Path(out) / f"{qid}.json", {"query_id": qid,
            "packet_hash": audit["queries"][qid]["packet_hash"], "annotation": "human_reviewed",
            "human_reviewed": True, "reviewer": reviewer, "review_notes": notes,
            "labels": list(rows.values()), "errors": []})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    exp = sub.add_parser("export")
    exp.add_argument("--run", required=True)
    exp.add_argument("--labels")
    exp.add_argument("--out", required=True)
    imp = sub.add_parser("import")
    imp.add_argument("--run", required=True)
    imp.add_argument("--csv", required=True)
    imp.add_argument("--out", required=True)
    imp.add_argument("--reviewer", required=True)
    imp.add_argument("--notes", required=True)
    args = parser.parse_args()
    if args.command == "export":
        export(args.run, args.labels, args.out)
    else:
        import_review(args.run, args.csv, args.out, args.reviewer, args.notes)
