"""Independent blind AI pass, then disagreement adjudication. Never human gold."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluation.common import attempted_json, digest, read, user_llm, write_new
from evaluation.retrieval import JUDGE


def validate_labels(value, expected):
    rows = value.get("labels")
    if not isinstance(rows, list) or len(rows) != len(expected) or {r["candidate_id"] for r in rows} != expected:
        raise ValueError("All candidates exactly once required")
    if any(type(r.get("grade")) is not int or r["grade"] not in (0, 1, 2) or not r.get("reason") for r in rows):
        raise ValueError("Invalid grade/reason")


def review_query(qid, entry, run, initial, out, llm):
    output = out / f"{qid}.json"
    if output.exists():
        return read(output)
    packet = read(run / "packets" / f"{qid}.json")
    annotation = read(initial / f"{qid}.json")
    if digest(packet) != entry["packet_hash"] or annotation["packet_hash"] != entry["packet_hash"] or annotation["errors"]:
        raise ValueError(f"Incomplete or changed initial labels: {qid}")
    first = {r["candidate_id"]: r for r in annotation["labels"]}
    if set(first) != set(entry["mapping"]):
        raise ValueError("Incomplete initial candidates")
    second = {}
    # Second pass never sees initial scores or source/rank.
    for start in range(0, len(packet["candidates"]), 15):
        batch = {**packet, "candidates": packet["candidates"][start:start + 15]}
        expected = {r["candidate_id"] for r in batch["candidates"]}
        result = attempted_json(llm, JUDGE + "\n这是独立复核：逐项检查相关性，不假定任何先前结论。",
            json.dumps(batch, ensure_ascii=False), out / "blind-pass" / qid / str(start),
            lambda value: validate_labels(value, expected))
        second.update({r["candidate_id"]: r for r in result["labels"]})
    disputed = [c for c in packet["candidates"] if first[c["candidate_id"]]["grade"] != second[c["candidate_id"]]["grade"]]
    final = dict(second)
    for start in range(0, len(disputed), 15):
        candidates = [{**c, "opinion_a": first[c["candidate_id"]], "opinion_b": second[c["candidate_id"]]} for c in disputed[start:start+15]]
        batch = {**packet, "candidates": candidates}
        expected = {c["candidate_id"] for c in candidates}
        result = attempted_json(llm, JUDGE + "\n两次AI标注有分歧。独立按规则仲裁，不投票、不折中凑分，给出确定等级及具体理由。",
            json.dumps(batch, ensure_ascii=False), out / "adjudication" / qid / str(start),
            lambda value: validate_labels(value, expected))
        final.update({r["candidate_id"]: r for r in result["labels"]})
    record = {"query_id": qid, "packet_hash": digest(packet), "annotation": "ai_blind_double_pass_adjudicated",
        "human_reviewed": False, "ai_reviewed": True, "reviewer_model": llm.model,
        "reviewer_independence": "same configured model; separate blind pass, no human gold",
        "labels": [final[c["candidate_id"]] for c in packet["candidates"]],
        "first_labels": list(first.values()), "second_labels": list(second.values()),
        "disagreements": len(disputed), "changes_from_initial": sum(final[c]["grade"] != first[c]["grade"] for c in first), "errors": []}
    write_new(output, record)
    print(json.dumps({"review": qid, "candidates": len(first), "disagreements": len(disputed), "changes": record["changes_from_initial"]}), flush=True)
    return record


def run(args):
    directory, initial, out = Path(args.run), Path(args.initial), Path(args.out)
    if out.exists() and not args.resume:
        raise FileExistsError("Choose new AI review directory")
    audit = read(directory / "audit.json")
    llm, usage = user_llm(args.user_id)
    def process(item):
        qid, entry = item
        return review_query(qid, entry, directory, initial, out, llm)
    with ThreadPoolExecutor(max_workers=2) as pool:
        records = list(pool.map(process, audit["queries"].items()))
    if not (out / "summary.json").exists():
        count = sum(len(r["labels"]) for r in records)
        disagreements = sum(r["disagreements"] for r in records)
        write_new(out / "summary.json", {"queries": len(records), "candidates": count,
            "blind_pass_agreement": 1-disagreements/count, "disagreements": disagreements,
            "adjudicated_grade_changes": sum(r["changes_from_initial"] for r in records),
            "human_reviewed": False, "ai_reviewed": True})
    write_new(out / f"usage-{len(list(out.glob('usage-*.json')))+1}.json", usage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--initial", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--resume", action="store_true")
    run(parser.parse_args())
