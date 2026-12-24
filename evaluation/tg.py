"""Controlled one-main-question sessions using the unchanged runtime decision path.

Not full interview sessions. History is frozen before evaluation; each evaluation
gets a separate graph copy, so earlier test events never train later tests.
"""
import argparse
import copy
import json
import shutil
import time
from pathlib import Path

from evaluation.common import digest, read, user_llm, write_new


def make_state(case, session_id, chains, material, hits):
    from app.schemas.interview import InterviewState, PerQuestion
    project = case["project"]
    state = InterviewState(session_id=session_id, resume_raw=json.dumps(project, ensure_ascii=False),
        profile={"projects": [project], "skills": ["Java"]}, stage="ASKING", total_rounds=4,
        target_role="Java 后端开发工程师", project_chains=chains, retrieved_questions=hits,
        tg_material=material,
        plan=[{"qid": "q1", "type": "project", "topic": project["name"], "text": case["question"],
               "rubric": "考察业务状态、实现机制和故障边界，未提及实现不得假定已完成。"}],
        per_question={"q1": PerQuestion(pending_asked_text=case["question"]).to_dict()},
        history=[{"role": "interviewer", "text": case["question"]}])
    return state


def outcome(event, historical_ids):
    return {"applied": bool(event.get("applied")),
        "historical_reuse": bool(event.get("applied") and event.get("chain_triggered")
            and event.get("source") == "chain" and event.get("chain_node_id") in historical_ids)}


def run(args):
    from app.config import settings
    from app.services.graph_retrieval_runtime import GraphRetrievalRuntime
    from app.services.interviewer_engine import InterviewEngine
    from app.services.project_cross import build_project_chains
    from app.services.tg_graph import TraceGraphStore
    out = Path(args.out).resolve()
    if out.exists() and not getattr(args, "resume", False):
        raise FileExistsError("Choose a new TG run directory")
    cases = read(Path(args.prepared) / "tg_sessions.json")
    families = sorted({s["family"] for s in cases})
    if args.families:
        chosen = set(args.families.split(","))
        if not chosen <= set(families):
            raise ValueError("Unknown family")
        cases = [s for s in cases if s["family"] in chosen]
    llm, usage = user_llm(args.user_id)
    from evaluation.recorded_model import RecordedModel
    llm = RecordedModel(llm, out / "calls")
    runtime = GraphRetrievalRuntime(llm)
    manifest = {"scope": "controlled_single_main_question_sessions",
        "data_hash": digest(cases), "history_count": sum(s["phase"] == "history" for s in cases),
        "evaluation_count": sum(s["phase"] == "evaluation" for s in cases),
        "model": llm.model, "provider": llm.provider,
        "history_policy": "all nodes existing before evaluation, including generated but not triggered candidates",
        "test_policy": "frozen history copied per test; current chains compete; no test-to-test adaptation",
        "answer_policy": "authored before historical/current chain generation; one fixed answer per main question"}
    if (out / "manifest.json").exists():
        if read(out / "manifest.json") != manifest:
            raise ValueError("Cannot resume changed TG protocol/data/model")
    else:
        write_new(out / "manifest.json", manifest)
    history_path = out / "history.json"
    if not history_path.exists():
        write_new(history_path, {"schema_version": 2, "nodes": {}, "edges": {}, "runs": []})
    historical_ids = set(read(history_path)["nodes"])
    events = []
    for index, case in enumerate(cases, 1):
        is_history = case["phase"] == "history"
        event_path = out / "events" / f'{case["session_id"]}.json'
        if event_path.exists():
            saved = read(event_path)
            if not is_history:
                events.append(saved)
            continue
        record = None
        for attempt in range(1, 4):
            attempt_directory = out / "session-attempts" / case["session_id"] / str(attempt)
            if (attempt_directory / "failure.json").exists():
                continue
            attempt_directory.mkdir(parents=True, exist_ok=True)
            graph_path = attempt_directory / "graph.json"
            if graph_path.exists():
                raise ValueError("Interrupted TG session without terminal ledger; inspect before resume")
            shutil.copyfile(history_path, graph_path)
            started = time.perf_counter()
            try:
                record = execute_case(case, index, graph_path, historical_ids, llm, runtime)
                record["attempt"] = attempt
                record["seconds"] = time.perf_counter() - started
                record["status"] = "success"
                write_new(attempt_directory / "result.json", record)
                if is_history:
                    shutil.copyfile(graph_path, history_path)
                    historical_ids = set(read(history_path)["nodes"])
                write_new(event_path, record)
                break
            except Exception as exc:
                record = None
                write_new(attempt_directory / "failure.json", {"status": "failed", "error_type": type(exc).__name__,
                    "seconds": time.perf_counter() - started})
        if record is None:
            record = {"session": case, "status": "failed", "applied": False, "historical_reuse": False}
            write_new(event_path, record)
        if not is_history:
            events.append(record)
        print(json.dumps({"session": case["session_id"], "phase": case["phase"], "status": record["status"],
            "applied": record["applied"], "historical_reuse": record["historical_reuse"]}), flush=True)
    summary = {}
    for stratum in ("same_project", "transfer_project", "all", "excluding_development_cache"):
        subset = [e for e in events if stratum == "all" or e["session"].get("stratum") == stratum
            or stratum == "excluding_development_cache" and e["session"]["family"] != "cache"]
        applied = sum(e["applied"] for e in subset)
        reused = sum(e["historical_reuse"] for e in subset)
        summary[stratum] = {"sessions": len(subset), "successful_sessions": sum(e["status"] == "success" for e in subset),
            "failed_sessions": sum(e["status"] != "success" for e in subset), "applied_followups": applied,
            "historical_followups": reused, "reuse_rate": reused / applied if applied else None}
    if not (out / "summary.json").exists():
        write_new(out / "summary.json", {"scope": "synthetic_single_main_question_sessions",
            "summary": summary, "historical_node_count": len(historical_ids), "history_hash": digest(read(history_path)),
            "limits": ["Not full interviews", "Not a quality score or proof of saved generation cost",
                       "Model source attribution needs independent review against saved input_state and message"]})
    write_new(out / f"usage-{len(list(out.glob('usage-*.json')))+1}.json", usage)


def execute_case(case, index, graph_path, historical_ids, llm, runtime):
        from app.config import settings
        from app.services.interviewer_engine import InterviewEngine
        from app.services.project_cross import build_project_chains
        from app.services.tg_graph import TraceGraphStore
        # This process-local override points solely to the new run directory.
        # The application process and its live TG file are never changed.
        settings.tg_graph_path = str(graph_path)
        store = TraceGraphStore(graph_path)
        graph_result = runtime.retrieve_projects({"projects": [case["project"]]}, roles=["java_backend"],
            target_role="Java 后端开发工程师", material_limit=8, seed=20261224)
        anchors = graph_result["projects"][0]
        session_id = 2000000 + index
        before_ids = set(read(graph_path)["nodes"])
        retrieved = store.retrieve(scene_anchor_ids=anchors["scene_ids"], concept_anchor_ids=anchors["concept_ids"],
            session_id=session_id, max_nodes=12)
        material = [{"project": case["project"]["name"], **retrieved}]
        chains = build_project_chains(llm, {"projects": [case["project"]]}, target_role="Java 后端开发工程师",
            role_ids=["java_backend"], project_material=graph_result["hits"], role_material=[], session_id=session_id)
        if not chains:
            raise ValueError(f'No current chain for {case["session_id"]}; no synthetic success substituted')
        for chain in chains:
            ingested = store.ingest_chain(chain, scene_anchor_ids=anchors["scene_ids"],
                concept_anchor_ids=anchors["concept_ids"], session_id=session_id)
            for node, saved in zip(chain["chains"], ingested["nodes"], strict=True):
                node["tg_probe_id"] = saved["probe_id"]
        engine = InterviewEngine(llm)
        hits = [{**hit, "question_id": hit["graph_question_id"], "canonical_question_id": hit["graph_canonical_question_id"]}
                for hit in graph_result["hits"]]
        state = make_state(case, session_id, chains, material, hits)
        input_state = copy.deepcopy(state.to_dict())
        state, message = engine.handle_answer(state, case["answer"])
        event = state.per_question["q1"]["followup_events"][-1]
        # Current chain IDs may resolve to an identical, pre-existing TG probe.
        mapped = {n["chain_node_id"]: n["tg_probe_id"] for c in chains for n in c["chains"]}
        resolved_id = mapped.get(event["chain_node_id"], event["chain_node_id"])
        eligible_history = historical_ids & {n["id"] for n in retrieved["nodes"]}
        record = {"session": case, "numeric_session_id": session_id, "input_state": input_state,
            "graph_diagnostics": graph_result["projects"],
            "existing_ids_before_current_generation": sorted(before_ids), "event": event,
            "resolved_probe_id": resolved_id, "message": message,
            "current_candidate_overlaps_history": resolved_id in historical_ids,
            **outcome(event, eligible_history)}
        return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepared", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--user-id", required=True, type=int)
    parser.add_argument("--families", default="", help="Comma-separated subset for smoke only")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    try:
        run(args)
    except Exception as exc:
        if not isinstance(exc, FileExistsError) and Path(args.out).exists() and not (Path(args.out) / "summary.json").exists() and not (Path(args.out) / "failure.json").exists():
            write_new(Path(args.out) / "failure.json", {"status": "failed_incomplete",
                "error_type": type(exc).__name__, "completed_events": len(list((Path(args.out) / "events").glob("*.json"))),
                "message": "No reuse-rate result is valid for this incomplete run; retain all artifacts"})
        raise
