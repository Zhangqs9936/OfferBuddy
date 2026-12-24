"""Read saved retrieval evidence; never perform retrieval or model calls."""
from __future__ import annotations

import json
from zipfile import BadZipFile
from typing import Callable


def object_json(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def object_value(value) -> dict:
    return value if isinstance(value, dict) else {}


def list_value(value) -> list:
    return value if isinstance(value, list) else []


def configured_graph():
    from app.services.graph_retrieval_runtime import GraphRetrievalRuntime
    return GraphRetrievalRuntime(None).graph


def build_provenance(state: dict, graph_loader: Callable = configured_graph) -> dict:
    diagnostics = state.get("retrieval_diagnostics") or {}
    if not isinstance(diagnostics, dict):
        diagnostics = {}
    nodes = {}
    snapshot_status = "unavailable"
    hashes = object_value(object_value(diagnostics.get("release")).get("output_sha256"))
    if all(hashes.get(key) for key in ("nodes.jsonl", "edges.jsonl")):
        try:
            graph = graph_loader()
            current = object_value(object_value(getattr(graph, "runtime_manifest", None)).get("output_sha256"))
            if all(hashes[key] == current.get(key) for key in ("nodes.jsonl", "edges.jsonl")):
                nodes = graph.nodes
                snapshot_status = "matched"
            else:
                snapshot_status = "mismatch"
        except (OSError, ValueError, KeyError, BadZipFile):
            snapshot_status = "unavailable"
    saved = {}
    for question in list_value(state.get("retrieved_questions")):
        if isinstance(question, dict):
            for key in ("question_id", "canonical_question_id"):
                if question.get(key):
                    saved[str(question[key])] = question

    def node(node_id):
        node_id = str(node_id or "")
        return {"id": node_id, "name": str(nodes.get(node_id, {}).get("name") or node_id)}

    projects = []
    for project in list_value(diagnostics.get("projects")):
        if not isinstance(project, dict):
            continue
        item = {key: project.get(key) for key in (
            "project_id", "project_name", "candidate_count", "shortlist_count", "selected_count",
            "rerank_status", "rerank_error", "seed_ms", "retrieval_ms", "rerank_ms")}
        for kind in ("scene", "concept"):
            item[kind + "s"] = [{**node(e.get("id")), "evidence": str(e.get("evidence") or ""),
                                  "reason": str(e.get("reason") or "")}
                                 for e in list_value(project.get(kind + "_evidence")) if isinstance(e, dict)]
        projects.append(item)
    questions = []
    for selected in list_value(diagnostics.get("selected")):
        if not isinstance(selected, dict):
            continue
        question_id = str(selected.get("graph_question_id") or "")
        original = saved.get(question_id) or next((saved[str(qid)] for qid in list_value(selected.get("graph_source_question_ids")) if isinstance(qid, (str, int)) and str(qid) in saved), {})
        text = original.get("question") or nodes.get(question_id, {}).get("name") or ""
        paths = []
        for path in list_value(selected.get("graph_paths")):
            if not isinstance(path, dict):
                continue
            paths.append({"channel": path.get("channel"), "kind": path.get("kind"),
                          "steps": [{"source": node(step.get("src_id")), "relation": step.get("relation"),
                                     "target": node(step.get("dst_id"))}
                                    for step in list_value(path.get("steps")) if isinstance(step, dict)]})
        questions.append({"id": question_id, "project_id": selected.get("graph_project_id"),
                          "text": str(text), "text_source": "session" if original.get("question") else "snapshot" if text else "unavailable",
                          "channels": [str(c) for c in list_value(selected.get("graph_channels")) if isinstance(c, str)], "paths": paths})
    return {"backend": diagnostics.get("backend") or "unknown", "snapshot": diagnostics.get("snapshot"),
            "snapshot_status": snapshot_status, "error": diagnostics.get("error"),
            "projects": projects, "questions": questions}
