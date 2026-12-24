"""A real-model, short end-to-end smoke run in the isolated extension DB only.

Answers are explicit software acceptance material, never a personal assessment.
Uses bundled trusted reference code to check local judging, not production isolation.
"""
import json
import os
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import select

from app.db import SessionLocal
from app.models import User
from app.services.auth_service import create_token
from app.services.code_judger import get_problem


if os.environ.get("EXTENSION_ACCEPTANCE") != "1" or "extensions-verified.db" not in os.environ.get("DATABASE_URL", ""):
    raise SystemExit("Requires isolated extensions-verified.db and EXTENSION_ACCEPTANCE=1")
with SessionLocal() as db:
    user = db.scalar(select(User).where(User.username == "zqs12345"))
    token = create_token(user.id, user.password_hash)

evidence = {"scope": "fresh real-model smoke; fictional resume, handwritten test answers, bundled reference code"}
path = Path("/app/data/extensions-main-flow.json")
def save():
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
with httpx.Client(base_url="http://127.0.0.1:8001", headers={"Authorization": f"Bearer {token}"}, timeout=290) as client:
    def call(method, route, **kwargs):
        response = client.request(method, route, **kwargs)
        response.raise_for_status()
        return response.json()
    resume = call("POST", "/api/resume/sample/use")
    created = call("POST", "/api/interview/session", json={"resume_id": resume["id"], "interview_mode": "full", "interview_type": "full",
        "question_count": 4, "adaptive_rounds": False, "dedup_scope": "none", "target_role": "Java 后端开发工程师", "skip_coding": False})
    session_id = created["session_id"]
    evidence["session_id"] = session_id
    save()
    print(f"Created session {session_id}", flush=True)
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        progress = call("GET", f"/api/interview/session/{session_id}/create-progress")
        if progress["status"] == "ready":
            break
        if progress["status"] == "failed":
            raise AssertionError(progress)
        time.sleep(2)
    else:
        raise AssertionError("planning deadline")
    evidence["planning"] = progress
    evidence["turns"] = []
    print("Planning ready", flush=True)
    for turn in range(16):
        view = call("GET", f"/api/interview/session/{session_id}")
        if view["stage"] == "FINISHED":
            break
        common = {"submission_id": f"extension_{uuid.uuid4().hex}", "expected_version": view["version"]}
        started = time.perf_counter()
        coding = view.get("current_coding")
        if coding:
            slug = coding["slug"]
            problem = get_problem(slug)
            assert problem and problem.get("reference"), f"No trusted bundled reference for {slug}"
            result = call("POST", f"/api/interview/session/{session_id}/code/submit", json={**common, "slug": slug, "code": problem["reference"], "language": "python"})
            assert result["judge"]["final"] == "accepted", result
            detail = {"kind": "coding", "slug": slug, "final": result["judge"]["final"],
                      "hidden": result["judge"].get("hidden", {}).get("total")}
        else:
            if view["stage"] == "INTRO":
                answer = "这是软件回归验收，我依据系统内置虚拟简历练习，并非本人经历。我学习 Java、Spring Boot、Redis 与 MySQL；黑马点评侧重缓存一致性、Stream 异步消费及订单幂等；客服项目侧重 RAG 检索与流式响应。不把虚拟简历的性能数字当作本次测量。"
            elif view["current_question_type"] == "project" and len(evidence["turns"]) < 3:
                answer = "以黑马点评的订单链路为例，我先为业务订单建立唯一约束，再用事务保存订单和库存变更。消息只有在事务提交后才确认，提交后宕机导致重投时先检查订单终态；相同订单直接确认，不再扣库存。Redis Lua 只保证 Redis 内原子性，数据库还需唯一约束与事务。Pending 接管前需检查消费者存活，慢任务可能并发执行，因此不能把接管当互斥。恢复测试应覆盖提交前、提交后确认前的崩溃点，并比较最终库存和订单数；这里是设计说明，没有宣称已测得吞吐提升。"
            else:
                answer = "跳过"
            result = call("POST", f"/api/interview/session/{session_id}/answer", json={**common, "text": answer})
            detail = {"kind": view["current_question_type"] or "intro", "followup_round": view["current_followup_round"], "skipped": answer == "跳过"}
        detail.update({"next_stage": result["stage"], "seconds": round(time.perf_counter() - started, 2)})
        evidence["turns"].append(detail)
        save()
        print(json.dumps(detail, ensure_ascii=False), flush=True)
    final = call("GET", f"/api/interview/session/{session_id}")
    assert final["status"] == "finished", final
    report = call("GET", f"/api/interview/session/{session_id}/report")
    assert report["report"]["generation_status"] == "success", report
    provenance = call("GET", f"/api/interview/session/{session_id}/retrieval")
    assert provenance["questions"] and provenance["snapshot_status"] == "matched"
    evidence["result"] = {"status": final["status"], "stage": final["stage"], "rounds_used": final["rounds_used"],
        "generation_status": report["report"]["generation_status"], "retrieval_questions": len(provenance["questions"])}
    save()
    print(json.dumps(evidence["result"], ensure_ascii=False), flush=True)
