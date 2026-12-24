"""Paired phase-only serial/parallel benchmark from saved real exercise answers."""
import argparse
import copy
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean, median

from evaluation.common import digest, read, user_llm, write_new


def freeze_inputs(out):
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models import InterviewSession
    from app.schemas.interview import InterviewState, PerQuestion
    from app.services.interviewer_engine import InterviewEngine
    from app.prompts.interview import FOLLOW_UP_SYSTEM, SCORE_SYSTEM
    from app.services.interviewer_engine.constants import ANSWER_TRUNCATE
    target = Path(out)
    if target.exists():
        raise FileExistsError("Choose a new input directory")
    candidates, seen = [], set()
    with SessionLocal() as db:
        sessions = db.scalars(select(InterviewSession).where(InterviewSession.user_id == 2,
            InterviewSession.id.in_([1, 3])).order_by(InterviewSession.id)).all()
        for session in sessions:
            final = InterviewState.from_dict(json.loads(session.state_json))
            for index, question in enumerate(final.plan):
                if question.get("type") == "coding":
                    continue
                pq = final.per_question[question["qid"]]
                for turn_index, turn in enumerate(pq.get("turns", [])):
                    answer, asked = turn.get("answer", ""), turn.get("question", "")
                    if not asked or not answer or answer.strip() == "跳过":
                        continue
                    key = digest([asked, answer])
                    if key in seen:
                        continue
                    seen.add(key)
                    matches = [i for i in range(1, len(final.history)) if
                        final.history[i].get("role") == "candidate" and final.history[i].get("text") == answer
                        and final.history[i - 1].get("role") == "interviewer"
                        and final.history[i - 1].get("text") == asked]
                    if len(matches) != 1:
                        raise ValueError("Cannot reconstruct exact recorded question/answer boundary")
                    state = copy.deepcopy(final)
                    state.stage, state.cursor = "ASKING", index
                    state.history = state.history[:matches[0] + 1]
                    state.per_question = {q["qid"]: copy.deepcopy(final.per_question[q["qid"]]) if i < index
                        else PerQuestion().to_dict() for i, q in enumerate(final.plan)}
                    current = state.per_question[question["qid"]]
                    current.update(answers=[t["answer"][:ANSWER_TRUNCATE] for t in pq["turns"][:turn_index]] + [answer[:ANSWER_TRUNCATE]],
                        turns=copy.deepcopy(pq["turns"][:turn_index]), followups_so_far=turn_index,
                        pending_asked_text=asked, pending_reference_answer=turn.get("reference_answer", ""))
                    engine = InterviewEngine(None)
                    calls = [[FOLLOW_UP_SYSTEM, engine._question_context(state, question["qid"]) +
                        "\n\n【候选人最新回答】\n" + answer],
                        [SCORE_SYSTEM, engine._score_context(state, question["qid"], answer_only=answer[:ANSWER_TRUNCATE])]]
                    candidates.append({"input_id": f"session-{session.id}-q{index+1}-turn{turn_index+1}",
                        "source_session": session.id, "question_type": question["type"],
                        "answer_chars": len(answer), "question": asked, "answer": answer,
                        "calls": calls, "calls_hash": digest(calls),
                        "reconstruction": "exact adjacent history question/answer boundary; future history removed"})
    # Six fixed records spanning both sessions; no selection by timing outcomes.
    first = [x for x in candidates if x["source_session"] == 1]
    second = [x for x in candidates if x["source_session"] == 3]
    selected = first[:4] + second[:2]
    if len(selected) != 6:
        raise ValueError(f"Need six reconstructed inputs across two sessions, found {len(selected)}")
    write_new(target / "inputs.json", selected)
    write_new(target / "manifest.json", {"inputs_hash": digest(selected), "inputs": len(selected),
        "sessions": [1, 3], "selection": "first four valid turns from session1 plus first two from session3",
        "data": "existing fictional-resume exercises; no human population claim", "repeats": 3,
        "warmup_pairs": 1, "order": "alternate serial/parallel and parallel/serial by pair index"})
    return len(selected)


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return None
    return ordered[min(len(ordered)-1, int((len(ordered)-1)*fraction))]


def paired_summary(records):
    good, failed = [], []
    for record in records:
        if record.get("warmup"):
            continue
        modes = record["modes"]
        if all(modes[m]["status"] == "success" for m in ("serial", "parallel")):
            good.append(record)
        else:
            failed.append(record)
    by_input = {}
    for record in good:
        by_input.setdefault(record["input_id"], []).append(record)
    groups = [{"input_id": key, "pairs": len(rows),
        "serial_seconds": mean(r["modes"]["serial"]["seconds"] for r in rows),
        "parallel_seconds": mean(r["modes"]["parallel"]["seconds"] for r in rows)} for key, rows in by_input.items()]
    serial = [r["modes"]["serial"]["seconds"] for r in good]
    parallel = [r["modes"]["parallel"]["seconds"] for r in good]
    rng = random.Random(20261224)
    improvements = []
    if groups:
        for _ in range(10000):
            sample = rng.choices(groups, k=len(groups))
            count = sum(x["pairs"] for x in sample)
            a = sum(x["serial_seconds"] * x["pairs"] for x in sample) / count
            b = sum(x["parallel_seconds"] * x["pairs"] for x in sample) / count
            improvements.append((a-b)/a)
    total = len(good) + len(failed)
    return {"scope": "followup_decision_and_scoring_phase_only", "planned_pairs": total,
        "valid_pairs": len(good), "failed_pairs": len(failed), "valid_inputs": len(groups),
        "serial_mean_seconds": mean(serial) if serial else None,
        "parallel_mean_seconds": mean(parallel) if parallel else None,
        "serial_median_seconds": median(serial) if serial else None,
        "parallel_median_seconds": median(parallel) if parallel else None,
        "reduction_fraction": (mean(serial)-mean(parallel))/mean(serial) if serial else None,
        "bootstrap_estimator": "resample input clusters retaining every valid pair; ratio of pooled means",
        "input_cluster_bootstrap_95": [percentile(improvements, .025), percentile(improvements, .975)],
        "per_input": groups, "failed_pair_ids": [r["pair_id"] for r in failed],
        "limits": ["Only paired successes contribute latency estimate; failures separately retained",
            "Provider load and stochastic response length uncontrolled; check token distributions",
            "No end-to-end round or quality-equivalence claim"]}


def run(args):
    inputs = read(Path(args.inputs) / "inputs.json")
    frozen = read(Path(args.inputs) / "manifest.json")
    if digest(inputs) != frozen["inputs_hash"]:
        raise ValueError("Frozen inputs changed")
    out = Path(args.out)
    if out.exists():
        raise FileExistsError("Timing runs never overwrite")
    llm, usage = user_llm(args.user_id)
    write_new(out / "manifest.json", {**frozen, "model": llm.model, "provider": llm.provider,
        "timeout": 90, "automatic_retries": 0, "concurrency_parallel": 2,
        "sampling_temperature": 0.5, "clock": "perf_counter monotonic wall time",
        "schedule": "one warmup, then repeat-major/input-minor paired AB/BA"})
    schedule = [(inputs[0], -1)] + [(item, repeat) for repeat in range(3) for item in inputs]
    records = []
    for index, (item, repeat) in enumerate(schedule):
        pair_id = "warmup" if repeat < 0 else f"r{repeat+1}-{item['input_id']}"
        record = {"pair_id": pair_id, "input_id": item["input_id"], "warmup": repeat < 0,
            "calls_hash": item["calls_hash"], "order": ["serial", "parallel"] if index%2 == 0 else ["parallel", "serial"], "modes": {}}
        for mode in record["order"]:
            usage_start = len(usage)
            started = time.perf_counter()
            try:
                values = ([llm.chat_json(*call) for call in item["calls"]] if mode == "serial"
                    else llm.chat_json_many([tuple(c) for c in item["calls"]]))
                elapsed = time.perf_counter()-started
                judge, grade = values
                if type(judge.get("needs_follow_up")) is not bool or type(grade.get("score")) not in (int, float) or not 1 <= grade["score"] <= 10:
                    raise ValueError("Invalid followup/score structure")
                result = {"status": "success", "seconds": elapsed,
                    "response_chars": [len(json.dumps(v, ensure_ascii=False)) for v in values], "responses": values}
            except Exception as exc:
                result = {"status": "failed", "seconds": time.perf_counter()-started, "error_type": type(exc).__name__}
            result["usage"] = usage[usage_start:]
            record["modes"][mode] = result
            write_new(out / "modes" / f"{pair_id}-{mode}.json", result)
        write_new(out / "pairs" / f"{pair_id}.json", record)
        records.append(record)
        print(json.dumps({"pair": pair_id, "results": {m: {k:v for k,v in r.items() if k in ("status", "seconds", "error_type")} for m,r in record["modes"].items()}}), flush=True)
    write_new(out / "summary.json", paired_summary(records))
    write_new(out / "usage.json", usage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--out", required=True)
    bench = sub.add_parser("run")
    bench.add_argument("--inputs", required=True)
    bench.add_argument("--out", required=True)
    bench.add_argument("--user-id", type=int, required=True)
    analysis = sub.add_parser("analyse")
    analysis.add_argument("--run", required=True)
    analysis.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        print(freeze_inputs(args.out))
    elif args.command == "analyse":
        pairs = [read(p) for p in (Path(args.run) / "pairs").glob("*.json")]
        result = paired_summary(pairs)
        result["analysis_note"] = "Bootstrap retains pair counts within resampled input clusters; raw measurements unchanged"
        write_new(args.out, result)
        print(result)
    else:
        run(args)
