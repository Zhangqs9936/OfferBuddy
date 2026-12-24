"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Badge, Card, ErrorBanner, EmptyState, btnCls } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { DEMO_MODE } from "@/lib/demo";
import { DEMO_PROVENANCE, Evidence, Provenance } from "@/lib/extensions";

const lane = (value: string) => value === "kg" ? "SG 场景路" : value === "mg" ? "MG 知识点路" : value;
const rankLabels: Record<string, string> = { llm: "模型重排", rules_fallback: "规则兜底", not_needed: "无需重排", disabled: "未开启" };

function EvidenceList({ title, rows }: { title: string; rows: Evidence[] }) {
  return <Card className="min-w-0 p-5"><h2 className="mb-4 text-sm font-semibold text-slate-900">{title}</h2>
    {!rows.length && <p className="text-sm text-slate-500">本场未记录对应证据</p>}
    <div className="space-y-3">{rows.map(row => <details key={row.id} className="rounded-xl border border-blue-100 bg-blue-50/40 p-3">
      <summary className="cursor-pointer break-words text-sm font-medium text-blue-800">{row.name}</summary>
      <p className="mt-2 break-all font-mono text-[11px] text-slate-400">{row.id}</p>
      <blockquote className="mt-3 border-l-2 border-blue-300 pl-3 text-sm leading-6 text-slate-700">{row.evidence}</blockquote>
      <p className="mt-2 text-xs leading-5 text-slate-500">映射理由：{row.reason || "未记录"}</p>
    </details>)}</div></Card>;
}

export default function ClientPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const router = useRouter();
  const [data, setData] = useState<Provenance | null>(null);
  const [error, setError] = useState("");
  const [projectId, setProjectId] = useState("");
  const [channel, setChannel] = useState("all");
  const [search, setSearch] = useState("");
  const load = useCallback(async () => {
    setError(""); setData(null);
    try {
      const value = DEMO_MODE ? { ...DEMO_PROVENANCE, session_id: Number(sessionId) } : await api<Provenance>(`/api/interview/session/${sessionId}/retrieval`);
      setData(value); setProjectId(value.projects[0]?.project_id || ""); setChannel("all");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.push("/login");
      setError(e instanceof Error ? e.message : "读取失败");
    }
  }, [router, sessionId]);
  useEffect(() => { void load(); }, [load]);
  const project = data?.projects.find(p => p.project_id === projectId);
  const questions = data?.questions.filter(q => (!projectId || q.project_id === projectId)
    && (channel === "all" || (channel === "both" ? q.channels.includes("kg") && q.channels.includes("mg") : q.channels.includes(channel)))
    && `${q.text} ${q.id}`.toLowerCase().includes(search.toLowerCase())) || [];
  return <main className="mx-auto flex w-full max-w-6xl min-w-0 flex-col gap-5 px-4 py-6 sm:px-6 sm:py-8">
    <header className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs font-semibold tracking-wider text-blue-600">GRAPH RETRIEVAL · 面试 #{sessionId}</p><h1 className="mt-1 text-2xl font-bold text-slate-900">选题溯源</h1><p className="mt-2 text-sm leading-6 text-slate-500">从简历证据到入选参考题，查看这次选题的真实记录。</p></div><Link href={`/report/${sessionId}`} className={btnCls("secondary", "sm")}>返回报告</Link></header>
    {DEMO_MODE && <p role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">静态演示样例，统计和路径不代表当前账号的真实面试。</p>}
    {error && <ErrorBanner message={error} onRetry={load} />}
    {!data && !error && <Card className="animate-pulse p-8 text-sm text-slate-500" >正在读取选题记录…</Card>}
    {data && <>
      <Card className="flex flex-wrap items-center justify-between gap-3 p-4 text-xs text-slate-500"><div className="flex flex-wrap gap-2"><Badge tone={data.backend === "mgkg" ? "sky" : "amber"}>{data.backend === "mgkg" ? "GraphRAG" : data.backend === "legacy" ? "旧检索路径" : "未记录后端"}</Badge><Badge tone={data.snapshot_status === "matched" ? "green" : "amber"}>{data.snapshot_status === "matched" ? "同版本快照已校验" : data.snapshot_status === "mismatch" ? "快照版本不同，仅展示已存证据" : "无可核对快照"}</Badge></div><span className="break-all">{data.snapshot || "未记录快照名称"}</span></Card>
      {!data.projects.length ? <EmptyState title="本场没有可展示的图检索记录" desc={data.error ? `图流程记录的错误类型：${data.error}` : "历史会话或旧检索路径可能没有保存图证据；不会重新生成历史结果。"} /> : <>
        <div className="flex flex-wrap gap-2" aria-label="简历项目">{data.projects.map(p => <button type="button" key={p.project_id} aria-pressed={projectId === p.project_id} onClick={() => { setProjectId(p.project_id); setChannel("all"); }} className={btnCls(projectId === p.project_id ? "primary" : "secondary", "sm")}>{p.project_name || p.project_id}</button>)}</div>
        {project && <><section className="grid grid-cols-2 gap-3 md:grid-cols-4">{[["召回候选", project.candidate_count], ["重排短名单", project.shortlist_count], ["入选参考题", project.selected_count], ["重排方式", rankLabels[project.rerank_status] || "未记录"]].map(([label, value]) => <Card key={String(label)} className="p-4"><p className="text-xs text-slate-500">{label}</p><p className="mt-2 break-words text-xl font-semibold text-slate-900">{value ?? "未记录"}</p></Card>)}</section>
          <div className="grid min-w-0 gap-4 lg:grid-cols-2"><EvidenceList title="SG · 业务场景与简历证据" rows={project.scenes} /><EvidenceList title="MG · 知识点与简历证据" rows={project.concepts} /></div>
          <p className="text-xs leading-5 text-slate-500">阶段耗时：种子映射 {project.seed_ms == null ? "未记录" : `${(project.seed_ms / 1000).toFixed(2)}s`} · 图遍历 {project.retrieval_ms == null ? "未记录" : `${project.retrieval_ms.toFixed(1)}ms`} · 重排 {project.rerank_ms == null ? "未记录" : `${(project.rerank_ms / 1000).toFixed(2)}s`}{project.rerank_error ? ` · 重排错误：${project.rerank_error}` : ""}</p></>}
      </>}
      {!!data.questions.length && <Card className="min-w-0 p-4 sm:p-5"><div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-semibold text-slate-900">入选参考题 <span className="ml-1 text-sm font-normal text-slate-400">{questions.length} 条</span></h2><div className="flex flex-wrap gap-2"><select aria-label="召回通道" value={channel} onChange={e => setChannel(e.target.value)} className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"><option value="all">全部通道</option><option value="kg">SG 场景路</option><option value="mg">MG 知识点路</option><option value="both">双路命中</option></select><input aria-label="搜索参考题" placeholder="搜索题目或 ID" value={search} onChange={e => setSearch(e.target.value)} className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm" /></div></div>
        <p className="my-3 text-xs leading-5 text-slate-500">这里是备题参考材料，不等于实际提问。只呈现已记录的路径，不推断落选原因。</p>
        <div className="space-y-3">{questions.map((q, index) => <details key={`${q.project_id}:${q.id}:${index}`} className="min-w-0 rounded-xl border border-blue-100 p-4"><summary className="cursor-pointer break-words text-sm font-medium leading-6 text-slate-800">{q.text || `题目文本未保存 · ${q.id}`}</summary><div className="mt-3 flex flex-wrap gap-2">{q.channels.map(c => <Badge key={c} tone="sky">{lane(c)}</Badge>)}<Badge>{q.text_source === "snapshot" ? "题名来自同版本快照" : q.text_source === "session" ? "本场保存文本" : "仅保留 ID"}</Badge></div><p className="mt-2 break-all font-mono text-[11px] text-slate-400">{q.id}</p><div className="mt-3 space-y-3">{q.paths.length ? q.paths.map((path, i) => <div key={i} className="rounded-xl bg-slate-50 p-3"><p className="mb-2 text-xs font-semibold text-blue-700">路径 {i + 1} · {lane(path.channel)}</p>{path.steps.map((step, j) => <div key={j} className="mb-2 flex flex-wrap items-center gap-2 break-all text-xs leading-5"><span title={step.source.id}>{step.source.name}</span><span className="rounded bg-blue-100 px-2 text-blue-700">— {step.relation} →</span><span title={step.target.id}>{step.target.name}</span></div>)}</div>) : <p className="text-xs text-slate-500">未保存具体路径</p>}</div></details>)}</div>
        {!questions.length && <p className="py-8 text-center text-sm text-slate-500">没有符合筛选条件的参考题</p>}
      </Card>}
    </>}
  </main>;
}
