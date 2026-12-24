"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, Card, EmptyState, ErrorBanner, btnCls } from "@/components/ui";
import MarkdownRenderer from "@/components/MarkdownRenderer";
import { API_BASE, api, ApiError, getToken } from "@/lib/api";
import { DEMO_MODE } from "@/lib/demo";
import { DEMO_REPLAY, Replay, Segment, timestamp } from "@/lib/extensions";

export default function ClientPage() {
  const { recordingId } = useParams<{ recordingId: string }>();
  const router = useRouter();
  const [data, setData] = useState<Replay | null>(null);
  const [error, setError] = useState("");
  const [audioError, setAudioError] = useState("");
  const [audioUrl, setAudioUrl] = useState("");
  const [busy, setBusy] = useState("");
  const [selected, setSelected] = useState(0);
  const [startId, setStartId] = useState("");
  const [endId, setEndId] = useState("");
  const [loop, setLoop] = useState(false);
  const [time, setTime] = useState(0);
  const [tab, setTab] = useState("transcript");
  const [notice, setNotice] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const rangeRef = useRef<{ start: number; end: number } | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const base = `/api/minutes/recordings/${recordingId}/replay`;
  const apply = useCallback((value: Replay) => {
    audioRef.current?.pause(); rangeRef.current = null; setLoop(false); setData(value);
  }, []);
  const load = useCallback(async () => {
    setError("");
    try { apply(DEMO_MODE ? DEMO_REPLAY : await api<Replay>(base)); }
    catch (e) {
      if (e instanceof ApiError && e.status === 401) router.push("/login");
      setError(e instanceof Error ? e.message : "读取回放失败");
    }
  }, [apply, base, router]);
  useEffect(() => { setData(null); setSelected(0); void load(); }, [load]);
  useEffect(() => {
    const controller = new AbortController();
    controllerRef.current = controller;
    return () => { controller.abort(); audioRef.current?.pause(); rangeRef.current = null; };
  }, [recordingId]);
  const hasAudio = !!data?.has_audio;
  useEffect(() => {
    let url = "";
    const controller = new AbortController();
    setAudioUrl(""); setAudioError("");
    if (!hasAudio || DEMO_MODE) return;
    const token = getToken();
    fetch(`${API_BASE}/api/minutes/recordings/${recordingId}/audio`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
      .then(async response => { if (!response.ok) throw new Error("音频读取失败，请重新登录或检查文件"); return response.blob(); })
      .then(blob => { if (!controller.signal.aborted) { url = URL.createObjectURL(blob); setAudioUrl(url); } })
      .catch(e => { if (!controller.signal.aborted) setAudioError(e instanceof Error ? e.message : "音频读取失败"); });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [hasAudio, recordingId, data?.audio_revision]);
  const link = data?.links.find(item => item.qa_index === selected);
  const question = data?.questions.find(item => item.qa_index === selected);
  useEffect(() => {
    audioRef.current?.pause(); rangeRef.current = null; setLoop(false);
    setStartId(link?.start_id || ""); setEndId(link?.end_id || "");
  }, [selected, link?.start_id, link?.end_id]);
  const action = async (name: string, path: string, body?: object, method = "POST") => {
    if (!data || busy || DEMO_MODE) return;
    setBusy(name); setError(""); setNotice("");
    audioRef.current?.pause(); rangeRef.current = null;
    try {
      const value = await api<Replay>(base + path + (method === "DELETE" ? `&expected_revision=${data.source_revision}` : ""), { method, signal: controllerRef.current?.signal,
        ...(method === "DELETE" ? {} : { body: JSON.stringify({ expected_version: data.version, expected_revision: data.source_revision, ...body }) }) });
      apply(value); setNotice(`${name}完成`);
    } catch (e) {
      if (controllerRef.current?.signal.aborted) return;
      if (e instanceof ApiError && e.status === 401) router.push("/login");
      if (e instanceof ApiError && e.status === 409) await load();
      setError(e instanceof Error ? e.message : "操作失败");
    } finally { setBusy(""); }
  };
  const playRange = async (range: { start: number; end: number }) => {
    const audio = audioRef.current;
    if (!audio || !audioUrl || data?.audio_changed || range.end <= range.start) return;
    rangeRef.current = range;
    audio.currentTime = range.start; setTime(range.start);
    try { await audio.play(); setAudioError(""); }
    catch { setAudioError("浏览器未能播放音频，请点击播放器播放按钮重试"); }
  };
  const onTime = () => {
    const audio = audioRef.current;
    if (!audio) return;
    setTime(audio.currentTime);
    const range = rangeRef.current;
    if (range && audio.currentTime >= range.end) {
      if (loop) audio.currentTime = range.start;
      else { audio.pause(); rangeRef.current = null; }
    }
  };
  const choose = (index: number) => { audioRef.current?.pause(); rangeRef.current = null; setSelected(index); setNotice(""); };
  const activeSegment = data?.segments.find(s => s.start <= time && time < s.end);
  const canEdit = hasAudio && !!data?.segments.length && !data.audio_changed && !DEMO_MODE;
  return <main className="mx-auto flex w-full max-w-[1440px] min-w-0 flex-col gap-5 px-4 py-6 sm:px-6 sm:py-8">
    <header className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><p className="text-xs font-semibold tracking-wider text-blue-600">INTERVIEW REPLAY · 实战复盘</p><h1 className="mt-1 text-2xl font-bold text-slate-900">逐题定位回放</h1><p className="mt-2 break-words text-sm text-slate-500">{data?.title || "把每一条点评，连回你当时说的那段话。"}</p></div><Link href="/minutes" className={btnCls("secondary", "sm")}>返回实战复盘</Link></header>
    {DEMO_MODE && <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">静态演示：片段和点评为固定样例，没有示例音频，播放与保存仅在本地完整版开放。</p>}
    {error && <ErrorBanner message={error} onRetry={load} />}
    {notice && <p role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}
    {!data && !error && <Card className="animate-pulse p-8 text-sm text-slate-500">正在读取回放记录…</Card>}
    {data && <>
      <Card className="p-4 sm:p-5"><div className="flex flex-wrap items-center justify-between gap-3"><div className="flex flex-wrap gap-2"><Badge tone={data.stale ? "amber" : "sky"}>{data.stale ? "定位已过期" : `${data.links.length}/${data.questions.length} 题已定位`}</Badge><Badge>{data.segments.length} 个时间片段</Badge></div><div className="flex flex-wrap gap-2"><button type="button" disabled={!hasAudio || !!busy || DEMO_MODE} onClick={() => void action("生成时间片段", "/transcribe")} className={btnCls("secondary", "sm")}>{busy === "生成时间片段" ? "转写中，请稍候…" : data.segments.length ? "重新生成时间片段" : "生成时间片段"}</button><button type="button" disabled={!canEdit || !data.questions.length || !!busy} onClick={() => void action("自动定位", "/align")} className={btnCls("primary", "sm")}>{busy === "自动定位" ? "定位中…" : "AI 定位问题"}</button></div></div>
        <p className="mt-3 text-xs leading-5 text-slate-500">生成时间片段会重新识别音频并清除本页旧定位；AI 定位会使用你的模型并产生用量，保留当前有效的人工修正。原逐字稿、点评和面试成绩不受影响。</p>
        {data.stale && <p role="status" className="mt-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-800">{data.audio_changed ? "音频已变化，请重新生成时间片段。" : "原逐字稿或点评已变化，旧定位已停用。请重新定位或手动选择范围。"}</p>}
        {!hasAudio && <p className="mt-3 text-sm text-slate-500">仅文本复盘，无法定位回放。你仍可查看原有点评。</p>}
        {audioError && <p role="alert" className="mt-3 text-sm text-rose-700">{audioError}</p>}
        {audioUrl && <audio ref={audioRef} aria-label="面试录音播放器" controls preload="metadata" src={audioUrl} onTimeUpdate={onTime} onError={() => setAudioError("浏览器无法解码此音频，请检查文件格式")} onEnded={() => { const range = rangeRef.current; if (loop && range) void playRange(range); }} className="mt-4 w-full" />}
      </Card>
      {!data.questions.length && <EmptyState title="还没有逐题复盘" desc="请先返回实战复盘中心生成 AI 分析。时间片段可以先行生成，原分析不会被覆盖。" />}
      <div className="grid min-w-0 gap-4 xl:grid-cols-[240px_minmax(0,1fr)_minmax(260px,0.8fr)]">
        <Card className="min-w-0 self-start p-3"><h2 className="px-2 py-2 text-sm font-semibold text-slate-900">本场问题</h2><div className="flex max-h-[560px] flex-col gap-2 overflow-auto">{data.questions.map(q => { const located = data.links.find(l => l.qa_index === q.qa_index); return <button type="button" key={q.qa_index} aria-pressed={selected === q.qa_index} onClick={() => choose(q.qa_index)} className={`rounded-xl border p-3 text-left transition focus-visible:outline-2 focus-visible:outline-blue-500 ${selected === q.qa_index ? "border-blue-300 bg-blue-50" : "border-transparent hover:bg-slate-50"}`}><span className="text-[11px] font-semibold text-blue-600">问题 {q.qa_index + 1} · {q.topic || "面试问答"}</span><p className="mt-1 break-words text-sm leading-6 text-slate-800">{q.question}</p><span className="mt-2 block text-xs text-slate-500">{located ? `${timestamp(located.start)}—${timestamp(located.end)} · ${located.source === "manual" ? "人工修正" : "自动定位"}` : "未定位"}</span></button>; })}</div></Card>
        <div className="min-w-0 xl:col-span-2"><div role="tablist" aria-label="回放内容" className="mb-3 inline-flex rounded-xl border border-slate-200 bg-white p-1 xl:hidden">{[["transcript", "时间逐字稿"], ["review", "本题点评"]].map(([id, label]) => <button type="button" key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={`rounded-lg px-3 py-2 text-sm ${tab === id ? "bg-blue-600 text-white" : "text-slate-600"}`}>{label}</button>)}</div>
          <div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(260px,0.8fr)]">
            <Card className={`min-w-0 p-4 sm:p-5 ${tab === "transcript" ? "" : "hidden xl:block"}`}><div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h2 className="text-sm font-semibold text-slate-900">时间逐字稿</h2><span className="text-xs text-slate-500">当前 {timestamp(time)}</span></div>
              <div className="mb-4 flex flex-wrap items-center gap-3"><button type="button" disabled={!link || !audioUrl || data.stale || !!busy} onClick={() => link && void playRange(link)} className={btnCls("primary", "sm")}>播放本题</button><label className="flex items-center gap-2 text-xs text-slate-600"><input type="checkbox" checked={loop} disabled={!link || !audioUrl || data.stale} onChange={e => setLoop(e.target.checked)} />单题循环</label>{link && <span className="text-xs text-blue-700">{timestamp(link.start)}—{timestamp(link.end)}</span>}</div>
              <div className="max-h-[480px] space-y-2 overflow-auto" aria-label="时间片段">{data.segments.map((s: Segment) => { const inside = !!link && s.start >= link.start && s.end <= link.end; return <button type="button" key={s.id} aria-current={activeSegment?.id === s.id ? "true" : undefined} disabled={!audioUrl || data.audio_changed} onClick={() => { setLoop(false); void playRange(s); }} className={`block w-full rounded-xl border p-3 text-left transition focus-visible:outline-2 focus-visible:outline-blue-500 disabled:cursor-default ${activeSegment?.id === s.id ? "border-blue-400 bg-blue-100" : inside ? "border-blue-100 bg-blue-50/50" : "border-slate-100 bg-slate-50/60"}`}><span className="font-mono text-[11px] text-blue-600">{timestamp(s.start)}—{timestamp(s.end)}</span><p className="mt-1 break-words text-sm leading-6 text-slate-700">{s.text}</p></button>; })}{!data.segments.length && <p className="py-8 text-center text-sm leading-6 text-slate-500">尚未生成时间片段。点击上方按钮开始；原文本转写保持不变。</p>}</div>
            </Card>
            <Card className={`min-w-0 self-start p-4 sm:p-5 ${tab === "review" ? "" : "hidden xl:block"}`}><h2 className="text-sm font-semibold text-slate-900">本题点评</h2>{question ? <><p className="mt-3 break-words text-sm font-medium leading-6 text-slate-800">{question.question}</p><p className="mt-3 text-xs font-semibold text-blue-600">当时回答摘要</p><p className="mt-1 text-sm leading-6 text-slate-600">{question.answer_summary || "未记录"}</p><p className="mt-4 text-xs font-semibold text-blue-600">待改进</p><ul className="mt-1 list-disc space-y-1 pl-4 text-sm leading-6 text-slate-600">{question.issues.map((issue, i) => <li key={i}>{issue}</li>)}</ul><details className="mt-4 rounded-xl border border-blue-100 p-3"><summary className="cursor-pointer text-sm font-medium text-blue-700">参考回答</summary><div className="mt-3"><MarkdownRenderer content={question.better_answer || "未记录参考回答"} /></div></details>
              <fieldset disabled={!canEdit || !!busy} className="mt-5 border-t border-slate-100 pt-4"><legend className="pt-4 text-xs font-semibold text-slate-700">手动校正本题范围</legend><label className="mt-2 block text-xs text-slate-500">起始片段<select aria-label="起始片段" value={startId} onChange={e => setStartId(e.target.value)} className="mt-1 block w-full min-w-0 rounded-lg border border-slate-200 bg-white p-2 text-sm"><option value="">请选择</option>{data.segments.map(s => <option value={s.id} key={s.id}>{timestamp(s.start)} · {s.text.slice(0, 24)}</option>)}</select></label><label className="mt-3 block text-xs text-slate-500">结束片段<select aria-label="结束片段" value={endId} onChange={e => setEndId(e.target.value)} className="mt-1 block w-full min-w-0 rounded-lg border border-slate-200 bg-white p-2 text-sm"><option value="">请选择</option>{data.segments.map(s => <option value={s.id} key={s.id}>{timestamp(s.end)} · {s.text.slice(0, 24)}</option>)}</select></label><div className="mt-3 flex flex-wrap gap-2"><button type="button" disabled={!startId || !endId || !canEdit || !!busy} className={btnCls("secondary", "sm")} onClick={() => void action("保存修正", `/links/${selected}`, { start_id: startId, end_id: endId }, "PUT")}>保存范围</button><button type="button" disabled={!link || !canEdit || !!busy} className={btnCls("ghost", "sm")} onClick={() => void action("重置定位", `/links/${selected}?expected_version=${data.version}`, undefined, "DELETE")}>重置定位</button></div></fieldset>
            </> : <p className="mt-4 text-sm text-slate-500">请选择一个问题</p>}</Card>
          </div>
        </div>
      </div>
    </>}
  </main>;
}
