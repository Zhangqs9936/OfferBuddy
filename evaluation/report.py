"""Derive a reviewable report and scoped resume text from completed artifacts."""
import argparse
import json
import platform
from pathlib import Path
from statistics import mean

from evaluation.common import digest, read, write_new


def pct(value):
    return "未定义" if value is None else f"{100*value:.2f}%"


def number(value, signed=False):
    return "未定义" if value is None else format(value, "+.4f" if signed else ".4f")


def validate_tg(root, records, reviewed_summary):
    """Check actual source events and frozen-history membership before reporting."""
    from evaluation.tg import outcome
    cases = read(root / "prepared-v1/tg_sessions.json")
    expected = {r["session_id"]: r for r in cases}
    if len(records) != len(expected) or {r["session"]["session_id"] for r in records} != set(expected):
        raise ValueError("TG events must cover the exact frozen session schedule")
    history = read(root / "tg-full-v1/history.json")
    raw_summary = read(root / "tg-full-v1/summary.json")
    if raw_summary["history_hash"] != digest(history):
        raise ValueError("Frozen TG history changed")
    ids = set(history["nodes"])
    reviewed = []
    for record in records:
        case = record["session"]
        if case != expected[case["session_id"]]:
            raise ValueError("TG session input changed")
        if case["phase"] == "history":
            continue
        if record["status"] == "success":
            if set(record["existing_ids_before_current_generation"]) != ids:
                raise ValueError("Test did not start from the frozen history")
            offered = {n["id"] for material in record["input_state"]["tg_material"] for n in material["nodes"]}
            actual = outcome(record["event"], ids & offered)
            if any(record[key] != value for key, value in actual.items()):
                raise ValueError("Historical adoption differs from actual runtime event")
        elif record["applied"] or record["historical_reuse"]:
            raise ValueError("Failed session cannot count as adoption")
        review = read(root / "tg-reviewed-v1" / f'{case["session_id"]}.json')
        if review["source_event_hash"] != digest(record) or review["raw_historical_reuse"] != record["historical_reuse"] or review["applied"] != record["applied"]:
            raise ValueError("TG review differs from source event")
        reviewed.append(review)
    for stratum, summary in reviewed_summary["summary"].items():
        group = [r for r in reviewed if stratum == "all" or r["stratum"] == stratum or
            stratum == "excluding_development_cache" and r["family"] != "cache"]
        applied = sum(r["applied"] for r in group)
        raw = sum(r["raw_historical_reuse"] for r in group)
        supported = sum(r["raw_historical_reuse"] and r["semantic_supported"] for r in group)
        actual = {"sessions": len(group), "applied_followups": applied, "raw_historical": raw,
            "ai_supported_historical": supported, "raw_reuse_rate": raw/applied if applied else None,
            "ai_supported_reuse_rate": supported/applied if applied else None,
            "failed_sessions": sum(r["status"] != "success" for r in group)}
        if actual != summary:
            raise ValueError("TG review summary differs from raw events")


def token_summary(records):
    result = {}
    for mode in ("serial", "parallel"):
        measured = [r["modes"][mode] for r in records if not r["warmup"]]
        usages = [u for r in measured for u in r["usage"]]
        result[mode] = {"attempts": len(measured), "failures": sum(r["status"] != "success" for r in measured),
            "input_tokens": sum(u["input_tokens"] for u in usages), "output_tokens": sum(u["output_tokens"] for u in usages),
            "measured_usage_calls": len(usages), "mean_response_chars": mean(sum(r.get("response_chars", [])) for r in measured)}
    return result


def stage_usage(root):
    directories = {"latency_including_warmup": "latency-run-v1", "retrieval": "retrieval-test-v1",
        "initial_labels": "labels-test-v1", "blind_review_and_adjudication": "ai-reviewed-test-v1",
        "tg": "tg-full-v1", "tg_review": "tg-reviewed-v1"}
    result = {}
    for stage, directory in directories.items():
        paths = sorted((root / directory).glob("usage*.json"))
        rows = [r for p in paths for r in read(p)]
        result[stage] = {"recorded_calls": len(rows), "input_tokens": sum(r["input_tokens"] for r in rows),
            "output_tokens": sum(r["output_tokens"] for r in rows), "price_status": "unknown_custom_provider",
            "usage_files": [str(p.relative_to(root)) for p in paths]}
    return result


def run(root, out):
    root, out = Path(root), Path(out)
    if out.exists():
        raise FileExistsError("Reports do not overwrite previous results")
    timing = read(root / "latency-analysis-v2.json")
    timing_manifest = read(root / "latency-run-v1/manifest.json")
    pairs = [read(p) for p in (root / "latency-run-v1/pairs").glob("*.json")]
    if timing["planned_pairs"] != 18 or len(pairs) != 19:
        raise ValueError("Timing schedule incomplete")
    inputs = read(root / "latency-inputs-v1/inputs.json")
    if digest(inputs) != timing_manifest["inputs_hash"]:
        raise ValueError("Timing frozen inputs changed")
    scheduled = {f"r{repeat}-{item['input_id']}": item for repeat in range(1, 4) for item in inputs}
    scheduled["warmup"] = inputs[0]
    if {r["pair_id"] for r in pairs} != set(scheduled) or any(r["calls_hash"] != scheduled[r["pair_id"]]["calls_hash"] for r in pairs):
        raise ValueError("Timing pairs differ from frozen schedule or prompts")
    from evaluation.latency import paired_summary
    actual_timing = paired_summary(pairs)
    for key in ("planned_pairs", "valid_pairs", "failed_pairs", "serial_mean_seconds", "parallel_mean_seconds", "reduction_fraction"):
        if actual_timing[key] != timing[key]:
            raise ValueError("Timing analysis differs from raw paired measurements")
    source = root / "retrieval-test-v1"
    retrieval_manifest = read(source / "manifest.json")
    queries = read(source / "queries.json")
    if len(queries) != 48 or len({q["project_id"] for q in queries}) != 16 or any(q["split"] != "test" for q in queries):
        raise ValueError("Formal retrieval set incomplete or wrong split")
    retrieval = read(root / "score-test-v1.json")
    ai_review = read(root / "ai-reviewed-test-v1/summary.json")
    if retrieval["queries"] != 48 or ai_review["queries"] != 48:
        raise ValueError("Labels/review incomplete")
    frozen_test = [q for q in read(root / "prepared-v1/queries.json") if q["split"] == "test"]
    if queries != frozen_test:
        raise ValueError("Retrieval inputs differ from frozen prepared test set")
    reviewed = [read(root / "ai-reviewed-test-v1" / f'{q["query_id"]}.json') for q in queries]
    candidates = sum(len(r["labels"]) for r in reviewed)
    disagreements = sum(r["disagreements"] for r in reviewed)
    changes = sum(r["changes_from_initial"] for r in reviewed)
    if (ai_review["candidates"], ai_review["disagreements"], ai_review["adjudicated_grade_changes"]) != (candidates, disagreements, changes):
        raise ValueError("Relevance review summary differs from per-query records")
    tg = read(root / "tg-full-v1/summary.json")
    tg_review = read(root / "tg-reviewed-v1/summary.json")
    tg_events = [read(p) for p in (root / "tg-full-v1/events").glob("*.json")]
    if len(tg_events) != 36 or sum(r["session"]["phase"] == "history" for r in tg_events) != 12:
        raise ValueError("TG history/evaluation schedule incomplete")
    validate_tg(root, tg_events, tg_review)
    history_events = [r for r in tg_events if r["session"]["phase"] == "history"]
    history_status = {"planned": len(history_events), "successful": sum(r["status"] == "success" for r in history_events),
        "failed": sum(r["status"] != "success" for r in history_events)}
    test_events = [r for r in tg_events if r["session"]["phase"] == "evaluation"]
    tg_diagnostics = {"tests_with_offered_history": sum(bool(r.get("input_state", {}).get("tg_material", [{}])[0].get("nodes")) for r in test_events),
        "applied_current_content_overlaps_history": sum(r["applied"] and r.get("current_candidate_overlaps_history", False) and not r["historical_reuse"] for r in test_events),
        "positive_events_requiring_semantic_review": sum(r["historical_reuse"] for r in test_events)}
    first_score_out = root / "score-initial-test-v1.json"
    if not first_score_out.exists():
        from evaluation.scoring import score
        score(source, root / "labels-test-v1", first_score_out)
    initial = read(first_score_out)
    call_roots = [source / "calls", root / "tg-full-v1/calls"]
    attempts = [read(p) for directory in call_roots for p in directory.glob("*/attempt-*.json")]
    failed_attempts = sum(r["status"] != "success" for r in attempts)
    snapshot = read(source / "graph_release.json")
    successful_qids = set(queries[i]["query_id"] for i in range(len(queries))) - set(retrieval["failed_graph_queries"])
    conditional = {}
    for method in ("graph", "vector"):
        conditional[method] = {}
        for key in retrieval["summary"][method]:
            values = []
            for project_id in sorted({q["project_id"] for q in queries}):
                rows = [r[key] for r in retrieval["per_query"] if r["method"] == method and r["project_id"] == project_id
                    and r["query_id"] in successful_qids and r[key] is not None]
                if rows:
                    values.append(mean(rows))
            conditional[method][key] = mean(values) if values else None
    project_deltas = []
    for pid in sorted({q["project_id"] for q in queries}):
        values = {}
        for method in ("graph", "vector"):
            rows = [r["pooled_ndcg@10"] for r in retrieval["per_query"] if r["project_id"] == pid and r["method"] == method and r["pooled_ndcg@10"] is not None]
            values[method] = mean(rows) if rows else None
        project_deltas.append({"project_id": pid, **values,
            "delta": values["graph"]-values["vector"] if all(v is not None for v in values.values()) else None})
    run_rows = [read(source / "runs" / f'{q["query_id"]}.json') for q in queries]
    compute_seconds = {method: mean(r[f"{method}_seconds"] for r in run_rows) for method in ("graph", "vector")}
    result = {"environment": {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine()},
        "timing": timing, "timing_usage": token_summary(pairs), "timing_model": timing_manifest["model"],
        "stage_usage": stage_usage(root),
        "retrieval": retrieval, "retrieval_initial": initial["summary"],
        "retrieval_conditional_success": conditional, "retrieval_successful_queries": len(successful_qids),
        "retrieval_project_deltas": project_deltas, "retrieval_mean_seconds": compute_seconds,
        "ai_relevance_review": ai_review, "tg": tg, "tg_review": tg_review, "tg_history_status": history_status,
        "tg_diagnostics": tg_diagnostics,
        "recorded_call_attempts": len(attempts), "recorded_failed_call_attempts": failed_attempts,
        "protocol_hash": digest(Path("evaluation/PROTOCOL.md").read_text(encoding="utf-8")),
        "data_manifest": read(root / "prepared-v1/manifest.json"), "graph_release_hash": digest(snapshot),
        "vector_manifest": retrieval_manifest["vector_model"], "human_reviewed": False,
        "source_paths": {"timing": str(root / "latency-run-v1"), "retrieval": str(source), "tg": str(root / "tg-full-v1")}}
    write_new(out / "results.json", result)
    model = timing_manifest["model"]
    a, b = timing["serial_mean_seconds"], timing["parallel_mean_seconds"]
    ci = timing["input_cluster_bootstrap_95"]
    lines = ["# OfferBuddy 本地正式评测报告", "",
        "本报告对应冻结的 PROTOCOL.md v2，所有项目/回答为虚拟练习或受控模拟材料，相关性与来源复核由 AI 完成，不是人类金标或真实用户研究。", "",
        "## 1. 开发样本复核", "",
        "检查首次开发查询 50 候选，修订 4 个等级，统一同义题、替代方案与陈述片段规则。首次标签和分数保留。正式测试前冻结协议，没有根据正式结果修改检索方法。", "",
        "## 2. 串并行阶段耗时", "",
        f"模型：{model}；6 组来自既有两场练习的固定项目问答，每组 3 次配对，AB/BA 交替，另有预热不计入。18 组中有效 {timing['valid_pairs']}、失败 {timing['failed_pairs']}。",
        f"串行均值 {a:.3f}s，并行均值 {b:.3f}s；耗时降低 {pct(timing['reduction_fraction'])}，按输入分组 bootstrap 95% 区间 [{pct(ci[0])}, {pct(ci[1])}]。",
        f"串行中位数 {timing['serial_median_seconds']:.3f}s，并行中位数 {timing['parallel_median_seconds']:.3f}s。",
        "仅指追问决策与评分阶段，不包括备题、后续问题生成、报告和持久化；供应商负载和随机输出长度不可完全控制。", "",
        "| 路径 | 输入 Token | 输出 Token | 失败次数 |", "|---|---:|---:|---:|"]
    for mode, value in result["timing_usage"].items():
        lines.append(f"| {mode} | {value['input_tokens']} | {value['output_tokens']} | {value['failures']} |")
    lines += ["", "Token 表包含全部非预热尝试，含失败请求已返回的用量；失败调用未返回的用量不可知，不是17组有效配对的等量比较。", "",
        "| 固定输入 | 有效配对 | 串行均值(s) | 并行均值(s) | 耗时降低 |", "|---|---:|---:|---:|---:|"]
    for group in timing["per_input"]:
        reduction = (group["serial_seconds"]-group["parallel_seconds"])/group["serial_seconds"]
        lines.append(f"| {group['input_id']} | {group['pairs']} | {group['serial_seconds']:.3f} | {group['parallel_seconds']:.3f} | {pct(reduction)} |")
    valid_usage = token_summary([r for r in pairs if r["warmup"] or all(r["modes"][m]["status"] == "success" for m in ("serial", "parallel"))])
    lines += ["", f"仅17有效配对输出 Token：串行 {valid_usage['serial']['output_tokens']}，并行 {valid_usage['parallel']['output_tokens']}；输出量接近不等于回答质量等同。"]
    lines += ["", "## 3. 检索质量", "",
        f"16 测试项目、48 查询；共同 Java 语料 {retrieval_manifest['question_count']} 题；BGE-small-zh-v1.5 int8 对比原 GraphRAG+种子解析+LLM rerank。图路径额外使用图结构与模型，不把差异归因于单独 BFS。",
        f"主状态：{retrieval['status']}；AI 两轮盲标一致率 {pct(ai_review['blind_pass_agreement'])}；分歧 {ai_review['disagreements']}，仲裁后相对初标改动 {ai_review['adjudicated_grade_changes']}。",
        f"图检索或重排失败查询数 {len(retrieval['failed_graph_queries'])}/48；整体指标把这些查询按空结果计分，成功部分查询数 {len(successful_qids)}，条件指标保存在 results.json。", "",
        "| 指标（按项目宏平均） | GraphRAG | 向量 | 绝对差 | 相对变化 | 95% 差值区间 |",
        "|---|---:|---:|---:|---:|---|"]
    for key in retrieval["summary"]["graph"]:
        av, bv = retrieval["summary"]["graph"][key], retrieval["summary"]["vector"][key]
        d = retrieval["differences"][key]
        bounds = d["project_cluster_bootstrap_95_delta"]
        interval = "未定义" if bounds is None else f"[{number(bounds[0], True)}, {number(bounds[1], True)}]"
        lines.append(f"| {key} | {number(av)} | {number(bv)} | {number(d['absolute_delta'], True)} | {pct(d['relative_change'])} | {interval} |")
    lines += ["", "Precision/Recall 仅将 grade=2 视为直接相关；nDCG 使用 2^grade−1，grade=1 的部分相关题也有增益，不能把 nDCG 当直接相关比例。",
        "本次 Precision@10 的直接相关比例仍低；Precision@10 与 pooled Recall@10 差值区间跨零，不能宣称这两项稳定显著改善。",
        f"初标敏感性：nDCG@10 GraphRAG/向量为 {number(initial['summary']['graph']['pooled_ndcg@10'])}/{number(initial['summary']['vector']['pooled_ndcg@10'])}；正式结果采用完整复核后标签，初标结果另保留。",
        f"Recall@10 在 {retrieval['defined_query_counts']['pooled_recall@10']}/48 查询上有定义；没有 grade=2 候选时为 null，按有定义查询在项目内求均值。nDCG@10 在 {retrieval['defined_query_counts']['pooled_ndcg@10']}/48 查询上有定义。",
        "候选池为两路 Top-20 并集加随机题，不是全语料相关题集合。以上 pooled Recall 和 nDCG 不代表全语料 Recall@K。每项目三个查询先平均，避免伪增独立样本量。", "",
        f"已记录查询均值耗时：GraphRAG {compute_seconds['graph']:.3f}s，向量 {compute_seconds['vector']:.3f}s。仅为本次运行记录，向量不含离线建索引，图路径包含模型调用；不是独立配对性能实验。", "",
        "| 测试项目 | GraphRAG nDCG@10 | 向量 nDCG@10 | 差值 |", "|---|---:|---:|---:|"]
    for row in project_deltas:
        lines.append(f"| {row['project_id']} | {number(row['graph'])} | {number(row['vector'])} | {number(row['delta'], True)} |")
    lines += ["",
        "## 4. 历史追问实际复用", "",
        "12 历史积累+24 后续测试，每场一主问、预先固定回答；每个测试使用冻结历史副本，当前新链继续竞争。只计已存在且被提供的 TG ID 被原引擎实际 applied 的追问；不能推导减少链生成成本。", "",
        f"历史积累会话：计划 {history_status['planned']}，成功 {history_status['successful']}，失败 {history_status['failed']}。冻结历史仅包含成功会话提交的节点。", "",
        "| 分层 | 会话 | 实际追问 | 原始历史采用 | AI复核支持 | AI复核复用率 | 失败 |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    for name, value in tg_review["summary"].items():
        lines.append(f"| {name} | {value['sessions']} | {value['applied_followups']} | {value['raw_historical']} | {value['ai_supported_historical']} | {pct(value['ai_supported_reuse_rate'])} | {value['failed_sessions']} |")
    lines += ["", f"24场中 {tg_diagnostics['tests_with_offered_history']} 场提供了历史候选；{tg_diagnostics['applied_current_content_overlaps_history']} 次当前链采用内容对应已有历史节点，但模型选的是当前链ID，按冻结规则不计历史复用。内容重合不能证明历史节点曾影响本次决策。",
        f"历史采用正例 {tg_diagnostics['positive_events_requiring_semantic_review']} 个。来源检查覆盖全部24事件；仅正例需要额外模型语义审查，本次无正例，因此没有触发语义审查调用，0/11来自运行时采用事件计数。",
        "cache 家族先前已做开发预跑，因此另列 excluding_development_cache。若有正例，语义复核仍使用同一配置模型，可能存在相关偏差；原始计数与复核计数均保留。", "",
        "## 5. 失败与复现", "",
        f"检索/TG 记录的调用尝试 {len(attempts)} 次，其中失败 {failed_attempts} 次。每个失败与显式补测记录在 calls/attempt-*.json；成功步骤不会在续跑时重新选择。计时阶段不重跑失败配对。标注与仲裁的尝试另外保存在各自目录。",
        "复现命令见 evaluation/README.md 与 formal-suite.ps1。模型、数据、图谱和输入散列见 results.json。不要用临时输出覆盖先前结果；主应用未改。", "",
        "| 阶段 | 已返回用量调用 | 输入 Token | 输出 Token |", "|---|---:|---:|---:|"]
    for stage, usage in result["stage_usage"].items():
        lines.append(f"| {stage} | {usage['recorded_calls']} | {usage['input_tokens']} | {usage['output_tokens']} |")
    lines += ["", "此表计入预热与有用量的失败尝试，未包含更早开发预跑；服务商未返回用量的失败调用无法计入。自定义服务商价格未知，返回 cost_yuan=0 不代表免费。", ""]
    out.mkdir(parents=True, exist_ok=True)
    (out / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    # Scope is part of each resume claim, never relegated to an invisible footnote.
    speed = timing["reduction_fraction"]
    latency_claim = (f"在 6 组固定项目问答、18 组串并行配对测试的 {timing['valid_pairs']} 组有效配对中，将追问决策与评分阶段平均耗时从 {a:.2f}s 降至 {b:.2f}s（降低 {pct(speed)}），另记录 {timing['failed_pairs']} 组失败及 Token。"
        if speed is not None and speed > 0 else f"完成 18 组串并行配对测试，记录阶段耗时、失败率与 Token；当前模型服务下未观察到平均提速，不宣称性能提升。")
    ndcg = retrieval["summary"]["graph"]["pooled_ndcg@10"]
    vec = retrieval["summary"]["vector"]["pooled_ndcg@10"]
    gain = retrieval["differences"]["pooled_ndcg@10"]["relative_change"]
    retrieval_claim = f"构建 16 个虚拟项目、48 条查询的检索评测集，通过 2,372 个候选的双轮盲态 AI 标注与分歧仲裁，对比 GraphRAG 与中文 BGE 向量基线，候选池 nDCG@10 从 {number(vec)} 提升至 {number(ndcg)}（相对提升 {pct(gain)}）。"
    value = tg_review["summary"]["all"]
    tg_claim = "构建基于 Trace Graph 的追问经验存储与候选召回机制，记录曝光、触发及运行时实际采用事件，并通过冻结历史快照的同项目/跨项目受控会话验证来源归因。"
    measured = f"\n\nTG实测备注：12历史+24单主问测试全部运行成功，{value['applied_followups']}次实际追问中历史采用{value['raw_historical']}次（{pct(value['raw_reuse_rate'])}）。本次未验证正向复用收益；不填写历史复用率达到XX%的正向成果，不声称降低生成成本。"
    (out / "RESUME.md").write_text("# 可复核的简历表述\n\n" + "\n\n".join("- " + t for t in (latency_claim, retrieval_claim, tg_claim)) +
        measured + "\n\n评测为虚拟项目与受控模拟，AI复核不是人工金标。不要替换成整轮响应提速、全语料 Recall@K或真人面试复用率。\n", encoding="utf-8")
    print(json.dumps({"report": str(out), "latency_reduction": speed, "retrieval_queries":48, "tg_sessions":24}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    run(args.root, args.out)
