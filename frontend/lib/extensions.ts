export type Evidence = { id: string; name: string; evidence: string; reason: string };
export type GraphNode = { id: string; name: string };
export type ProvenanceQuestion = { id: string; project_id: string; text: string; text_source: string; channels: string[]; paths: { channel: string; kind: string; steps: { source: GraphNode; relation: string; target: GraphNode }[] }[] };
export type Provenance = {
  session_id: number; backend: string; snapshot?: string; snapshot_status: string; error?: string;
  projects: { project_id: string; project_name: string; candidate_count: number | null; shortlist_count: number | null; selected_count: number | null; rerank_status: string; rerank_error?: string; seed_ms: number | null; retrieval_ms: number | null; rerank_ms: number | null; scenes: Evidence[]; concepts: Evidence[] }[];
  questions: ProvenanceQuestion[];
};
export type Segment = { id: string; start: number; end: number; text: string };
export type ReplayLink = { qa_index: number; start_id: string; end_id: string; start: number; end: number; source: "manual" | "automatic"; evidence: string };
export type ReplayQuestion = { qa_index: number; question: string; topic: string; answer_summary: string; score: number | null; issues: string[]; better_answer: string };
export type Replay = { recording_id: number; title: string; has_audio: boolean; audio_revision: string; version: number; source_revision: string; stale: boolean; audio_changed: boolean; segments: Segment[]; links: ReplayLink[]; questions: ReplayQuestion[] };

export function timestamp(value: number): string {
  const seconds = Math.max(0, Math.floor(value));
  return `${Math.floor(seconds / 60).toString().padStart(2, "0")}:${(seconds % 60).toString().padStart(2, "0")}`;
}

// Explicit, offline-only examples for GitHub Pages. No backend or speech is fabricated.
export const DEMO_PROVENANCE: Provenance = {
  session_id: 1, backend: "mgkg", snapshot: "演示图快照", snapshot_status: "matched",
  projects: [{ project_id: "p1", project_name: "高并发秒杀服务（演示）", candidate_count: 80, shortlist_count: 20, selected_count: 2, rerank_status: "llm", seed_ms: 3200, retrieval_ms: 42, rerank_ms: 1800,
    scenes: [{ id: "scene:seckill", name: "秒杀与库存", evidence: "Redis Lua 原子校验库存", reason: "项目涉及优惠券秒杀" }],
    concepts: [{ id: "concept:redis.stream", name: "Redis Stream", evidence: "使用 Stream 异步落库", reason: "消息与消费恢复" }] }],
  questions: [
    { id: "question:demo1", project_id: "p1", text: "订单落库成功但消息确认失败，如何保证幂等？", text_source: "snapshot", channels: ["kg", "mg"], paths: [{ channel: "mg", kind: "knowledge", steps: [{ source: { id: "question:demo1", name: "消息幂等" }, relation: "TESTS", target: { id: "concept:redis.stream", name: "Redis Stream" } }] }] },
    { id: "question:demo2", project_id: "p1", text: "如何发现并恢复 Pending 中的消息？", text_source: "session", channels: ["mg"], paths: [] },
  ],
};
export const DEMO_REPLAY: Replay = {
  recording_id: 1, title: "实战面试逐题回放 · 静态演示", has_audio: false, audio_revision: "", version: 1, source_revision: "demo", stale: false, audio_changed: false,
  segments: [
    { id: "s1", start: 0, end: 6, text: "面试官：介绍一下秒杀项目的消息幂等方案。" },
    { id: "s2", start: 6, end: 17, text: "候选人：订单号有唯一约束，库存更新与订单创建放在同一个事务里。" },
    { id: "s3", start: 17, end: 24, text: "面试官：事务成功后，确认消息前进程崩溃怎么办？" },
    { id: "s4", start: 24, end: 38, text: "候选人：接管后先确认已有订单状态，避免重复扣库存，再确认消息。" },
  ],
  questions: [
    { qa_index: 0, topic: "消息幂等", question: "秒杀项目如何保证幂等？", answer_summary: "提到订单唯一约束与事务。", score: 80, issues: ["需要补充故障验证证据"], better_answer: "说明业务唯一性、事务边界和重复消费后的确认时机。" },
    { qa_index: 1, topic: "故障恢复", question: "数据库提交后、确认消息前宕机怎么办？", answer_summary: "接管后查询订单终态。", score: 75, issues: ["尚未说明慢消费者并发"], better_answer: "区分消息接管与执行互斥，并用数据库约束保证重复执行安全。" },
  ],
  links: [{ qa_index: 0, start_id: "s1", end_id: "s2", start: 0, end: 17, source: "automatic", evidence: "订单号有唯一约束" }, { qa_index: 1, start_id: "s3", end_id: "s4", start: 17, end: 38, source: "manual", evidence: "" }],
};
