"use client";

import Link from "next/link";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";

import {
  Badge,
  Card,
  IconArrowRight,
  IconCheck,
  IconMic,
  IconPlug,
  IconSparkles,
  IconUpload,
  IconWaveform,
  btnCls,
} from "@/components/ui";
import { ApiError, api, getToken } from "@/lib/api";

type McpTool = {
  name: string;
  description: string;
  inputSchema?: Record<string, unknown>;
};

type MinutesConfig = {
  mcp_url: string;
  auth_mode: "oauth" | "bearer";
  has_token: boolean;
  connected: boolean;
  last_status: string;
  last_error: string;
  last_tested_at: string | null;
  token_expires_at: string | null;
  tools: McpTool[];
};

type DimensionScore = {
  name: string;
  score: number;
  comment: string;
};

type QaItem = {
  index: number;
  question: string;
  topic: string;
  candidate_answer_summary: string;
  score: number;
  strengths: string[];
  issues: string[];
  better_answer: string;
};

type NextAction = {
  title: string;
  detail: string;
  focus_topic: string;
};

type AnalysisReport = {
  overall_score: number;
  grade: string;
  summary: string;
  interviewer_style?: string;
  dimensions?: DimensionScore[];
  qa_items?: QaItem[];
  highlights?: string[];
  gaps?: string[];
  followup_risks?: string[];
  next_actions?: NextAction[];
};

type RecordingItem = {
  id: number;
  title: string;
  company: string;
  target_role: string;
  interview_round: string;
  source: string;
  has_audio: boolean;
  audio_mime: string;
  audio_size_bytes: number;
  duration_seconds: number;
  mcp_note_id: string;
  status: string;
  error_message: string;
  overall_score: number | null;
  grade: string | null;
  transcript_preview: string;
  transcript?: string;
  analysis?: AnalysisReport | null;
  created_at: string | null;
};

const INPUT_CLS =
  "h-10 w-full rounded-xl border border-slate-200/90 bg-white/95 px-3.5 text-sm text-slate-900 placeholder-slate-400 outline-none transition-all focus:border-blue-400 focus:ring-2 focus:ring-blue-500/20";

const SOURCE_LABELS: Record<string, string> = {
  browser_record: "网页录音",
  audio_upload: "音频上传",
  mcp_import: "钉钉闪记 MCP",
  transcript_paste: "逐字稿导入",
};

function fmtTime(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function fmtDate(iso: string | null): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(
      d.getMinutes()
    ).padStart(2, "0")}`;
  } catch {
    return "";
  }
}

function scoreTone(score: number | null | undefined): "emerald" | "sky" | "amber" | "red" {
  if (score == null) return "sky";
  if (score >= 85) return "emerald";
  if (score >= 70) return "sky";
  if (score >= 55) return "amber";
  return "red";
}

export default function MinutesPage() {
  return (
    <Suspense>
      <MinutesStudio />
    </Suspense>
  );
}

function MinutesStudio() {
  const params = useSearchParams();

  // MCP 配置状态
  const [cfg, setCfg] = useState<MinutesConfig | null>(null);
  const [configOpen, setConfigOpen] = useState(false);
  const [mcpUrl, setMcpUrl] = useState("https://minutes.qwennote.cn/mcp");
  const [authMode, setAuthMode] = useState<"oauth" | "bearer">("oauth");
  const [bearerToken, setBearerToken] = useState("");
  const [cfgBusy, setCfgBusy] = useState(false);
  const [testBusy, setTestBusy] = useState(false);

  // 全局提示
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  // 输入模式 Tab: record | upload | mcp
  const [tab, setTab] = useState<"record" | "upload" | "mcp">("record");

  // 共享表单元信息
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [targetRole, setTargetRole] = useState("");
  const [interviewRound, setInterviewRound] = useState("一面");

  // 网页录音状态
  const [recording, setRecording] = useState(false);
  const [paused, setPaused] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [levels, setLevels] = useState<number[]>(() => Array(24).fill(12));
  const [recordedBlob, setRecordedBlob] = useState<Blob | null>(null);
  const [recordedPreviewUrl, setRecordedPreviewUrl] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);

  // 文件上传状态
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // 钉钉闪记 MCP 工具调用 & 逐字稿粘贴
  const [selectedTool, setSelectedTool] = useState("");
  const [toolArgsText, setToolArgsText] = useState("{}");
  const [toolRunning, setToolRunning] = useState(false);
  const [toolResultText, setToolResultText] = useState("");
  const [pastedTranscript, setPastedTranscript] = useState("");

  // 历史记录 & 当前选中详情
  const [items, setItems] = useState<RecordingItem[]>([]);
  const [selected, setSelected] = useState<RecordingItem | null>(null);
  const [editTranscript, setEditTranscript] = useState("");
  const [audioBlobUrl, setAudioBlobUrl] = useState<string | null>(null);
  const [transcribing, setTranscribing] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [savingTranscript, setSavingTranscript] = useState(false);

  const loadConfig = useCallback(async () => {
    try {
      const c = await api<MinutesConfig>("/api/minutes/config");
      setCfg(c);
      setMcpUrl(c.mcp_url || "https://minutes.qwennote.cn/mcp");
      setAuthMode(c.auth_mode === "bearer" ? "bearer" : "oauth");
      if (c.tools?.length && !selectedTool) {
        setSelectedTool(c.tools[0].name);
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        window.location.assign("/login");
      }
    }
  }, [selectedTool]);

  const loadList = useCallback(async (selectId?: number) => {
    try {
      const rows = await api<RecordingItem[]>("/api/minutes/recordings");
      setItems(rows);
      const targetId = selectId ?? selected?.id ?? rows[0]?.id;
      if (targetId) {
        const detail = await api<RecordingItem>(`/api/minutes/recordings/${targetId}`);
        setSelected(detail);
        setEditTranscript(detail.transcript || "");
      } else {
        setSelected(null);
        setEditTranscript("");
      }
    } catch {
      // handled on action
    }
  }, [selected?.id]);

  useEffect(() => {
    void loadConfig();
    void loadList();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (params.get("mcp") === "connected") {
      setNotice("钉钉闪记 MCP 授权成功！已自动发现可用工具，现在可直接同步闪记内容。");
      setConfigOpen(true);
      void loadConfig();
      window.history.replaceState({}, "", "/minutes");
    } else if (params.get("mcp_error")) {
      setError(`钉钉闪记 MCP 授权未完成：${params.get("mcp_error")}`);
      setConfigOpen(true);
      window.history.replaceState({}, "", "/minutes");
    }
  }, [params, loadConfig]);

  // 加载选中记录的音频流（携带 Bearer Token）
  useEffect(() => {
    let revoked = false;
    let url: string | null = null;
    setAudioBlobUrl(null);
    if (!selected?.id || !selected.has_audio) return;
    const token = getToken();
    fetch(`/api/minutes/recordings/${selected.id}/audio`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!blob || revoked) return;
        url = URL.createObjectURL(blob);
        setAudioBlobUrl(url);
      })
      .catch(() => {});
    return () => {
      revoked = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [selected?.id, selected?.has_audio]);

  // 清理录音资源
  const stopAudioMeter = useCallback(() => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = null;
    if (timerRef.current) window.clearInterval(timerRef.current);
    timerRef.current = null;
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      stopAudioMeter();
      if (recordedPreviewUrl) URL.revokeObjectURL(recordedPreviewUrl);
    };
  }, [stopAudioMeter, recordedPreviewUrl]);

  // -------- MCP 配置操作 --------
  async function saveMcpConfig(clearToken = false) {
    setError("");
    setNotice("");
    setCfgBusy(true);
    try {
      const updated = await api<MinutesConfig>("/api/minutes/config", {
        method: "PUT",
        body: JSON.stringify({
          mcp_url: mcpUrl.trim() || "https://minutes.qwennote.cn/mcp",
          auth_mode: authMode,
          bearer_token: clearToken ? "" : bearerToken.trim(),
          clear_token: clearToken,
        }),
      });
      setCfg(updated);
      setBearerToken("");
      setNotice(clearToken ? "已清除 MCP 授权令牌" : "MCP 配置已保存，点击「测试连接」验证并发现工具");
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存 MCP 配置失败");
    } finally {
      setCfgBusy(false);
    }
  }

  async function startOAuth() {
    setError("");
    setNotice("");
    setCfgBusy(true);
    try {
      const res = await api<{ authorize_url: string }>("/api/minutes/mcp/oauth/start", {
        method: "POST",
        body: JSON.stringify({
          mcp_url: mcpUrl.trim() || "https://minutes.qwennote.cn/mcp",
          frontend_origin: window.location.origin,
        }),
      });
      window.location.href = res.authorize_url;
    } catch (e) {
      setError(e instanceof Error ? e.message : "无法发起钉钉闪记 OAuth 授权");
      setCfgBusy(false);
    }
  }

  async function testMcp() {
    setError("");
    setNotice("");
    setTestBusy(true);
    try {
      const res = await api<{
        ok: boolean;
        tools: McpTool[];
        server_info?: { name?: string; version?: string };
        config: MinutesConfig;
      }>("/api/minutes/mcp/test", { method: "POST" });
      setCfg(res.config);
      if (res.tools?.length) setSelectedTool(res.tools[0].name);
      const serverName = res.server_info?.name || "钉钉闪记 MCP";
      setNotice(`连接成功！${serverName} 已返回 ${res.tools.length} 个可用工具。`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "连接测试失败");
      await loadConfig();
    } finally {
      setTestBusy(false);
    }
  }

  async function invokeMcpTool() {
    if (!selectedTool) return;
    setError("");
    setToolRunning(true);
    setToolResultText("");
    try {
      let args: Record<string, unknown> = {};
      if (toolArgsText.trim()) {
        args = JSON.parse(toolArgsText);
      }
      const res = await api<{ text: string; is_error: boolean }>("/api/minutes/mcp/call", {
        method: "POST",
        body: JSON.stringify({ tool_name: selectedTool, arguments: args }),
      });
      setToolResultText(res.text || "（工具返回空内容）");
      if (res.text) {
        setPastedTranscript(res.text);
        setNotice(`工具 ${selectedTool} 执行完成，结果已填入下方分析框，可直接导入并 AI 复盘。`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "调用 MCP 工具失败，请检查 JSON 参数格式");
    } finally {
      setToolRunning(false);
    }
  }

  // -------- 网页麦克风录音 --------
  async function startRecording() {
    setError("");
    setNotice("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      chunksRef.current = [];
      if (recordedPreviewUrl) {
        URL.revokeObjectURL(recordedPreviewUrl);
        setRecordedPreviewUrl(null);
      }
      setRecordedBlob(null);

      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
          ? "audio/webm"
          : "";
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        setRecordedBlob(blob);
        setRecordedPreviewUrl(URL.createObjectURL(blob));
        stopAudioMeter();
      };

      // Web Audio 实时声波
      const ctx = new AudioContext();
      audioCtxRef.current = ctx;
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 64;
      src.connect(analyser);
      const freq = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        analyser.getByteFrequencyData(freq);
        const bars: number[] = [];
        for (let i = 0; i < 24; i++) {
          const v = freq[i % freq.length] || 0;
          bars.push(Math.max(10, Math.min(100, Math.round((v / 255) * 100))));
        }
        setLevels(bars);
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);

      setElapsed(0);
      setPaused(false);
      setRecording(true);
      recorder.start(500);
      timerRef.current = window.setInterval(() => {
        setElapsed((n) => n + 1);
      }, 1000);
    } catch (e) {
      setError(
        e instanceof Error && e.name === "NotAllowedError"
          ? "浏览器麦克风权限被拒绝，请在地址栏允许麦克风访问，或切换「上传音频」模式。"
          : "无法启动麦克风录音，请检查设备权限或改用「上传音频」。"
      );
    }
  }

  function togglePause() {
    const rec = mediaRecorderRef.current;
    if (!rec) return;
    if (rec.state === "recording") {
      rec.pause();
      setPaused(true);
      if (timerRef.current) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
    } else if (rec.state === "paused") {
      rec.resume();
      setPaused(false);
      timerRef.current = window.setInterval(() => setElapsed((n) => n + 1), 1000);
    }
  }

  function stopRecording() {
    const rec = mediaRecorderRef.current;
    if (rec && rec.state !== "inactive") {
      rec.stop();
    }
    setRecording(false);
    setPaused(false);
    setLevels(Array(24).fill(12));
  }

  // -------- 上传录音/音频文件 --------
  async function submitAudio(blobOrFile: Blob, filename: string, source: "browser_record" | "audio_upload", autoTranscribe: boolean) {
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const fd = new FormData();
      fd.append("file", blobOrFile, filename);
      fd.append("title", title.trim() || `${company || "实战"}${targetRole ? ` · ${targetRole}` : ""}面试录音`);
      fd.append("company", company.trim());
      fd.append("target_role", targetRole.trim());
      fd.append("interview_round", interviewRound.trim());
      fd.append("source", source);
      fd.append("duration_seconds", String(source === "browser_record" ? elapsed : 0));

      const created = await api<RecordingItem>("/api/minutes/recordings/upload", {
        method: "POST",
        body: fd,
      });

      setRecordedBlob(null);
      setUploadFile(null);
      setTitle("");
      await loadList(created.id);
      setNotice("实战录音已保存！");

      if (autoTranscribe) {
        await runTranscribe(created.id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "上传录音失败");
    } finally {
      setSubmitting(false);
    }
  }

  async function submitTranscript(autoAnalyze: boolean) {
    if (pastedTranscript.trim().length < 10) {
      setError("请先粘贴或通过钉钉闪记 MCP 拉取至少 10 个字的面试对话内容");
      return;
    }
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const created = await api<RecordingItem>("/api/minutes/recordings/from-text", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim() || `${company || "实战"}${targetRole ? ` · ${targetRole}` : ""}面试复盘`,
          company: company.trim(),
          target_role: targetRole.trim(),
          interview_round: interviewRound.trim(),
          transcript: pastedTranscript.trim(),
          source: toolResultText ? "mcp_import" : "transcript_paste",
        }),
      });
      setPastedTranscript("");
      setToolResultText("");
      setTitle("");
      await loadList(created.id);
      setNotice("逐字稿已导入！");
      if (autoAnalyze) {
        await runAnalyze(created.id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "导入转写文本失败");
    } finally {
      setSubmitting(false);
    }
  }

  // -------- 单条记录操作：选择 / 转写 / 保存文本 / AI复盘 / 删除 --------
  async function selectRecording(id: number) {
    setError("");
    try {
      const detail = await api<RecordingItem>(`/api/minutes/recordings/${id}`);
      setSelected(detail);
      setEditTranscript(detail.transcript || "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载记录失败");
    }
  }

  async function runTranscribe(id: number) {
    setError("");
    setNotice("");
    setTranscribing(true);
    try {
      const updated = await api<RecordingItem>(`/api/minutes/recordings/${id}/transcribe`, {
        method: "POST",
      });
      setSelected(updated);
      setEditTranscript(updated.transcript || "");
      await loadList(updated.id);
      setNotice("语音转写完成！你可以核对修改专有名词后，点击「生成 AI 实战复盘」。");
    } catch (e) {
      setError(e instanceof Error ? e.message : "语音转写失败");
    } finally {
      setTranscribing(false);
    }
  }

  async function saveTranscriptEdits() {
    if (!selected) return;
    setSavingTranscript(true);
    setError("");
    try {
      const updated = await api<RecordingItem>(`/api/minutes/recordings/${selected.id}`, {
        method: "PUT",
        body: JSON.stringify({ transcript: editTranscript }),
      });
      setSelected(updated);
      setNotice("逐字稿修改已保存");
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSavingTranscript(false);
    }
  }

  async function runAnalyze(id: number) {
    setError("");
    setNotice("");
    setAnalyzing(true);
    try {
      // 如果编辑过当前文本先自动保存
      if (selected && selected.id === id && editTranscript !== (selected.transcript || "")) {
        await api(`/api/minutes/recordings/${id}`, {
          method: "PUT",
          body: JSON.stringify({ transcript: editTranscript }),
        });
      }
      const updated = await api<RecordingItem>(`/api/minutes/recordings/${id}/analyze`, {
        method: "POST",
      });
      setSelected(updated);
      setEditTranscript(updated.transcript || "");
      await loadList(updated.id);
      setNotice("AI 实战复盘报告已生成！");
    } catch (e) {
      setError(e instanceof Error ? e.message : "AI 复盘分析失败");
    } finally {
      setAnalyzing(false);
    }
  }

  async function deleteRecording(id: number) {
    if (!window.confirm("确认删除这条实战录音与复盘记录？（本地音频文件也会一并删除）")) return;
    try {
      await api(`/api/minutes/recordings/${id}`, { method: "DELETE" });
      setNotice("记录已删除");
      if (selected?.id === id) setSelected(null);
      await loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : "删除失败");
    }
  }

  const analysis = selected?.analysis ?? null;

  return (
    <div className="mx-auto flex w-full max-w-[1380px] flex-1 flex-col gap-6 px-5 py-7 md:px-8">
      {/* 顶部科技光感 Banner */}
      <section className="relative overflow-hidden rounded-3xl border border-blue-200/70 bg-gradient-to-br from-white via-blue-50/65 to-cyan-50/70 p-6 shadow-[0_18px_50px_-24px_rgba(37,99,235,0.22)] md:p-7">
        <div
          aria-hidden
          className="pointer-events-none absolute -right-16 -top-20 h-64 w-64 rounded-full bg-gradient-to-br from-sky-400/25 via-indigo-400/20 to-transparent blur-3xl"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute -bottom-24 left-1/3 h-52 w-72 rounded-full bg-cyan-300/20 blur-3xl"
        />

        <div className="relative flex flex-col justify-between gap-4 md:flex-row md:items-center">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-blue-200/80 bg-white/85 px-3 py-1 text-xs font-semibold text-blue-700 shadow-xs">
              <span className="h-2 w-2 rounded-full bg-gradient-to-r from-blue-500 to-cyan-400 shadow-[0_0_8px_rgba(14,165,233,0.8)]" />
              REAL INTERVIEW STUDIO · 钉钉闪记 MCP
            </div>
            <h1 className="mt-3 text-2xl font-bold tracking-tight text-slate-900 md:text-3xl">
              实战面试录音与复盘中心
            </h1>
            <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-slate-600">
              网页直接录音、上传实战面试音频，或一键连接{" "}
              <span className="font-medium text-blue-700">钉钉闪记 / QwenNote MCP</span>{" "}
              同步转写记录；由 OfferBuddy 深度还原每道面试题并生成高分重构话术。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div
              className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-medium backdrop-blur-sm ${
                cfg?.connected
                  ? "border-emerald-200 bg-emerald-50/90 text-emerald-700"
                  : "border-blue-200/80 bg-white/85 text-slate-600"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  cfg?.connected
                    ? "bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.8)]"
                    : "bg-amber-400"
                }`}
              />
              {cfg?.connected
                ? `钉钉闪记 MCP 已连接（${cfg.tools.length} 个工具）`
                : cfg?.has_token
                  ? "MCP 令牌已配置（待测试）"
                  : "钉钉闪记 MCP 未授权"}
            </div>
            <button
              type="button"
              onClick={() => setConfigOpen((v) => !v)}
              className={btnCls(configOpen ? "primary" : "secondary", "md")}
            >
              <IconPlug className="h-4 w-4" />
              {configOpen ? "收起 MCP 配置" : "MCP 连接配置"}
            </button>
          </div>
        </div>
      </section>

      {notice ? (
        <div className="animate-fade-in flex items-center justify-between rounded-2xl border border-emerald-200 bg-emerald-50/90 px-4 py-3 text-sm text-emerald-800">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice("")} className="ml-4 cursor-pointer rounded-lg border border-emerald-200 bg-white/85 px-2.5 py-1 text-xs font-medium text-emerald-700 transition hover:bg-emerald-100">
            关闭
          </button>
        </div>
      ) : null}

      {error ? (
        <div className="animate-fade-in flex items-center justify-between rounded-2xl border border-rose-200 bg-rose-50/95 px-4 py-3 text-sm text-rose-700">
          <span>{error}</span>
          <button type="button" onClick={() => setError("")} className="ml-4 cursor-pointer rounded-lg border border-rose-200 bg-white/85 px-2.5 py-1 text-xs font-medium text-rose-700 transition hover:bg-rose-100">
            关闭
          </button>
        </div>
      ) : null}

      {/* 可折叠 MCP 连接配置抽屉 */}
      {configOpen ? (
        <Card className="animate-fade-up border-blue-200/80 bg-white/95 p-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
            <div>
              <h2 className="flex items-center gap-2 text-base font-semibold text-slate-900">
                <IconPlug className="h-4.5 w-4.5 text-blue-600" />
                钉钉闪记 / QwenNote MCP 服务配置
              </h2>
              <p className="mt-1 text-xs leading-5 text-slate-500">
                支持标准 MCP Streamable HTTP 协议及 OAuth 2.0 (PKCE + 动态客户端注册)。令牌采用加密存储，也可前往{" "}
                <Link href="/settings#mcp" className="font-medium text-blue-600 hover:underline">
                  模型设置 → MCP 集成
                </Link>{" "}
                统一管理。
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={testBusy} onClick={() => void testMcp()} className={btnCls("secondary", "sm")}>
                {testBusy ? "探测中…" : "测试连接 & 探测工具"}
              </button>
              {cfg?.has_token ? (
                <button type="button" disabled={cfgBusy} onClick={() => void saveMcpConfig(true)} className={btnCls("ghost", "sm")}>
                  清除授权
                </button>
              ) : null}
            </div>
          </div>

          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">MCP 服务地址 (Endpoint URL)</label>
              <input
                type="url"
                value={mcpUrl}
                onChange={(e) => setMcpUrl(e.target.value)}
                placeholder="https://minutes.qwennote.cn/mcp"
                className={INPUT_CLS}
              />
              <p className="mt-1 text-[11px] text-slate-400">
                默认连接阿里钉钉闪记官方地址：https://minutes.qwennote.cn/mcp
              </p>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">鉴权方式</label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setAuthMode("oauth")}
                  className={`h-10 rounded-xl border text-xs font-medium transition ${
                    authMode === "oauth"
                      ? "border-blue-500 bg-blue-50 text-blue-700 shadow-xs"
                      : "border-slate-200 bg-white text-slate-600 hover:border-blue-200"
                  }`}
                >
                  OAuth 2.0 一键授权（推荐）
                </button>
                <button
                  type="button"
                  onClick={() => setAuthMode("bearer")}
                  className={`h-10 rounded-xl border text-xs font-medium transition ${
                    authMode === "bearer"
                      ? "border-blue-500 bg-blue-50 text-blue-700 shadow-xs"
                      : "border-slate-200 bg-white text-slate-600 hover:border-blue-200"
                  }`}
                >
                  手动 Bearer Token
                </button>
              </div>
            </div>
          </div>

          {authMode === "oauth" ? (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-blue-100 bg-gradient-to-r from-blue-50/80 to-cyan-50/70 px-4 py-3.5">
              <div className="text-xs leading-5 text-slate-600">
                <strong className="text-slate-900">一键授权流程：</strong>
                自动向 <code className="rounded bg-white/80 px-1 py-0.5 text-blue-700">minutes.qwennote.cn</code>{" "}
                注册客户端并跳转官方授权页，批准后自动回跳并加密保存访问令牌（支持自动续期）。
              </div>
              <div className="flex gap-2">
                <button type="button" disabled={cfgBusy} onClick={() => void saveMcpConfig(false)} className={btnCls("secondary", "sm")}>
                  仅保存地址
                </button>
                <button type="button" disabled={cfgBusy} onClick={() => void startOAuth()} className={btnCls("primary", "sm")}>
                  {cfgBusy ? "跳转授权中…" : "一键授权连接钉钉闪记 →"}
                </button>
              </div>
            </div>
          ) : (
            <div className="mt-4 flex flex-col gap-3 md:flex-row md:items-end">
              <div className="flex-1">
                <label className="mb-1.5 block text-xs font-medium text-slate-700">
                  Bearer Access Token（Authorization: Bearer &lt;token&gt;）
                </label>
                <input
                  type="password"
                  value={bearerToken}
                  onChange={(e) => setBearerToken(e.target.value)}
                  placeholder={cfg?.has_token ? "已保存加密令牌（填入新 Token 可覆盖）" : "粘贴你的 MCP Bearer Token"}
                  className={INPUT_CLS}
                  autoComplete="off"
                />
              </div>
              <button type="button" disabled={cfgBusy} onClick={() => void saveMcpConfig(false)} className={btnCls("primary", "md")}>
                {cfgBusy ? "保存中…" : "保存 Token"}
              </button>
            </div>
          )}

          {cfg?.last_error ? (
            <p className="mt-3 text-xs text-rose-600">最近一次连接反馈：{cfg.last_error}</p>
          ) : null}

          {cfg?.tools?.length ? (
            <div className="mt-4 border-t border-slate-100 pt-4">
              <div className="text-xs font-semibold text-slate-700">已发现的 MCP 工具（{cfg.tools.length}）</div>
              <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {cfg.tools.map((t) => (
                  <button
                    key={t.name}
                    type="button"
                    onClick={() => {
                      setSelectedTool(t.name);
                      setTab("mcp");
                    }}
                    className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 text-left transition hover:border-blue-300 hover:bg-blue-50/60"
                  >
                    <div className="font-mono text-xs font-semibold text-blue-700">{t.name}</div>
                    <div className="mt-1 line-clamp-2 text-[11px] text-slate-500">{t.description || "点击在下方调用该工具"}</div>
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      ) : null}

      {/* 三合一实战输入工作台 */}
      <Card className="p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="inline-flex rounded-2xl border border-slate-200/80 bg-slate-50/90 p-1">
            {[
              { id: "record" as const, label: "网页实时录音", icon: <IconMic className="h-4 w-4" /> },
              { id: "upload" as const, label: "上传实战音频", icon: <IconUpload className="h-4 w-4" /> },
              { id: "mcp" as const, label: "钉钉闪记同步 / 逐字稿", icon: <IconWaveform className="h-4 w-4" /> },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition-all ${
                  tab === t.id
                    ? "bg-white text-blue-700 shadow-sm ring-1 ring-blue-100"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {t.icon}
                {t.label}
              </button>
            ))}
          </div>
          <span className="text-xs text-slate-400">支持 80MB 以内长音频 · 本地加密存储 · 随时删除</span>
        </div>

        {/* 公共面试元信息 */}
        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="复盘标题（选填，如：字节后端一面）"
            className={INPUT_CLS}
          />
          <input
            value={company}
            onChange={(e) => setCompany(e.target.value)}
            placeholder="目标公司（如：字节跳动 / 阿里）"
            className={INPUT_CLS}
          />
          <input
            value={targetRole}
            onChange={(e) => setTargetRole(e.target.value)}
            placeholder="应聘岗位（如：Java / 前端 / AI）"
            className={INPUT_CLS}
          />
          <select value={interviewRound} onChange={(e) => setInterviewRound(e.target.value)} className={INPUT_CLS}>
            <option value="一面">一面（技术基础/项目）</option>
            <option value="二面">二面（系统架构/深挖）</option>
            <option value="三面">三面（总监/技术视野）</option>
            <option value="HR面">HR / 综合面试</option>
            <option value="模拟实战">其他实战面试</option>
          </select>
        </div>

        {/* TAB 1: 网页实时录音 */}
        {tab === "record" ? (
          <div className="mt-5 rounded-2xl border border-blue-100 bg-gradient-to-br from-blue-50/60 via-white to-cyan-50/50 p-6">
            <div className="flex flex-col items-center justify-center gap-4 text-center">
              {/* 实时声波光柱 */}
              <div className="flex h-16 items-center justify-center gap-1.5">
                {levels.map((lv, idx) => (
                  <span
                    key={idx}
                    className="w-1.5 rounded-full bg-gradient-to-t from-blue-600 via-indigo-500 to-cyan-400 transition-all duration-75"
                    style={{
                      height: `${Math.max(14, lv)}%`,
                      opacity: recording && !paused ? 0.92 : 0.28,
                    }}
                  />
                ))}
              </div>

              <div className="font-mono text-3xl font-bold tracking-wider text-slate-900 tabular-nums">
                {fmtTime(elapsed)}
              </div>

              <div className="flex flex-wrap items-center justify-center gap-3">
                {!recording ? (
                  <button type="button" onClick={() => void startRecording()} className={btnCls("primary", "lg")}>
                    <IconMic className="h-4.5 w-4.5" />
                    {recordedBlob ? "重新录制" : "开始实战录音"}
                  </button>
                ) : (
                  <>
                    <button type="button" onClick={togglePause} className={btnCls("secondary", "lg")}>
                      {paused ? "继续录音" : "暂停录音"}
                    </button>
                    <button type="button" onClick={stopRecording} className={btnCls("danger", "lg")}>
                      停止并生成音频
                    </button>
                  </>
                )}
              </div>

              {recordedBlob && recordedPreviewUrl ? (
                <div className="mt-2 flex w-full max-w-xl flex-col gap-3 rounded-2xl border border-blue-200/80 bg-white/95 p-4 shadow-xs">
                  <audio controls src={recordedPreviewUrl} className="w-full" />
                  <div className="flex flex-wrap justify-end gap-2">
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void submitAudio(recordedBlob, `interview-${Date.now()}.webm`, "browser_record", false)}
                      className={btnCls("secondary", "sm")}
                    >
                      仅保存录音
                    </button>
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void submitAudio(recordedBlob, `interview-${Date.now()}.webm`, "browser_record", true)}
                      className={btnCls("primary", "sm")}
                    >
                      {submitting ? "保存并转写中…" : "保存并自动转写 →"}
                    </button>
                  </div>
                </div>
              ) : (
                <p className="text-xs text-slate-500">
                  适合在电脑端开启线上面试外放复盘或口述复盘；若需录制远程双端声音，也可使用钉钉闪记 / 录音卡录制后在右侧导入。
                </p>
              )}
            </div>
          </div>
        ) : null}

        {/* TAB 2: 上传实战音频 */}
        {tab === "upload" ? (
          <div className="mt-5">
            <label
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                const f = e.dataTransfer.files?.[0];
                if (f) setUploadFile(f);
              }}
              className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-10 text-center transition-all ${
                dragOver
                  ? "border-blue-500 bg-blue-50/70"
                  : "border-blue-200/80 bg-gradient-to-br from-slate-50/70 to-blue-50/30 hover:border-blue-400"
              }`}
            >
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-100/80 text-blue-600">
                <IconUpload className="h-6 w-6" />
              </div>
              <div className="text-sm font-semibold text-slate-800">
                {uploadFile ? uploadFile.name : "拖拽实战面试音频到这里，或点击选择文件"}
              </div>
              <div className="text-xs text-slate-500">
                {uploadFile
                  ? `大小 ${(uploadFile.size / 1024 / 1024).toFixed(2)} MB`
                  : "支持 MP3 / WAV / M4A / WebM / OGG / FLAC / AAC（最大 80MB）"}
              </div>
              <input
                type="file"
                accept=".mp3,.wav,.m4a,.webm,.ogg,.flac,.mp4,.aac,audio/*"
                className="hidden"
                onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
              />
            </label>

            {uploadFile ? (
              <div className="mt-4 flex justify-end gap-2">
                <button type="button" onClick={() => setUploadFile(null)} className={btnCls("ghost", "md")}>
                  清空
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitAudio(uploadFile, uploadFile.name, "audio_upload", false)}
                  className={btnCls("secondary", "md")}
                >
                  仅上传保存
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitAudio(uploadFile, uploadFile.name, "audio_upload", true)}
                  className={btnCls("primary", "md")}
                >
                  {submitting ? "上传并转写中…" : "上传并自动转写 →"}
                </button>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* TAB 3: 钉钉闪记 MCP 同步 & 逐字稿导入 */}
        {tab === "mcp" ? (
          <div className="mt-5 flex flex-col gap-4">
            {cfg?.connected && cfg.tools.length > 0 ? (
              <div className="rounded-2xl border border-blue-200/80 bg-blue-50/45 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-blue-800">从钉钉闪记 MCP 实时调用工具拉取记录</div>
                  <span className="text-[11px] text-blue-600">{cfg.mcp_url}</span>
                </div>
                <div className="mt-3 grid gap-3 md:grid-cols-[220px_1fr_auto]">
                  <select
                    value={selectedTool}
                    onChange={(e) => setSelectedTool(e.target.value)}
                    className={INPUT_CLS}
                  >
                    {cfg.tools.map((t) => (
                      <option key={t.name} value={t.name}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                  <input
                    value={toolArgsText}
                    onChange={(e) => setToolArgsText(e.target.value)}
                    placeholder='JSON 参数，如 {"limit": 10} 或 {}'
                    className={`${INPUT_CLS} font-mono text-xs`}
                  />
                  <button
                    type="button"
                    disabled={toolRunning}
                    onClick={() => void invokeMcpTool()}
                    className={btnCls("primary", "md")}
                  >
                    {toolRunning ? "拉取中…" : "调用 MCP 工具"}
                  </button>
                </div>
                {cfg.tools.find((t) => t.name === selectedTool)?.description ? (
                  <p className="mt-2 text-xs text-slate-600">
                    工具说明：{cfg.tools.find((t) => t.name === selectedTool)?.description}
                  </p>
                ) : null}
              </div>
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-dashed border-blue-200 bg-blue-50/35 px-4 py-3.5 text-xs text-slate-600">
                <span>尚未完成钉钉闪记 MCP 授权。授权后可直接在此列出并导入你的钉钉闪记面试转写记录。</span>
                <button type="button" onClick={() => setConfigOpen(true)} className={btnCls("secondary", "sm")}>
                  立即配置 MCP
                </button>
              </div>
            )}

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">
                面试对话逐字稿 / 钉钉闪记导出内容
              </label>
              <textarea
                rows={6}
                value={pastedTranscript}
                onChange={(e) => setPastedTranscript(e.target.value)}
                placeholder="在此粘贴钉钉闪记转写内容，或先通过上方 MCP 工具拉取后直接一键生成实战面试复盘报告…"
                className="w-full rounded-2xl border border-slate-200/90 bg-white/95 p-3.5 text-sm leading-6 text-slate-800 placeholder-slate-400 outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-500/20"
              />
              <div className="mt-3 flex justify-end gap-2">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitTranscript(false)}
                  className={btnCls("secondary", "md")}
                >
                  仅导入保存
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitTranscript(true)}
                  className={btnCls("primary", "md")}
                >
                  <IconSparkles className="h-4 w-4" />
                  {submitting ? "导入并复盘中…" : "导入并立即 AI 复盘"}
                </button>
              </div>
            </div>
          </div>
        ) : null}
      </Card>

      {/* 下半区：历史记录列表 + 深度复盘报告详情 */}
      <div className="grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
        {/* 左侧历史实战记录 */}
        <Card className="flex h-fit flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
            <h2 className="text-sm font-semibold text-slate-900">我的实战记录（{items.length}）</h2>
          </div>
          {items.length === 0 ? (
            <div className="px-5 py-12 text-center text-xs leading-6 text-slate-400">
              还没有实战录音记录。
              <br />
              在上方录制一段语音、上传音频，或导入钉钉闪记内容开始复盘吧。
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {items.map((item) => {
                const active = selected?.id === item.id;
                return (
                  <div
                    key={item.id}
                    onClick={() => void selectRecording(item.id)}
                    className={`cursor-pointer px-4 py-3.5 transition-colors ${
                      active ? "bg-blue-50/75" : "hover:bg-slate-50/80"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-semibold text-slate-900">{item.title}</div>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                          <span>{SOURCE_LABELS[item.source] || item.source}</span>
                          {item.company ? <span>· {item.company}</span> : null}
                          {item.created_at ? <span>· {fmtDate(item.created_at)}</span> : null}
                        </div>
                      </div>
                      {item.overall_score != null ? (
                        <Badge tone={scoreTone(item.overall_score)}>
                          {item.overall_score}分{item.grade ? ` · ${item.grade}` : ""}
                        </Badge>
                      ) : (
                        <Badge tone={item.status === "transcribed" ? "sky" : "zinc"}>
                          {item.status === "transcribed" ? "待复盘" : "待转写"}
                        </Badge>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        {/* 右侧：录音回放 + 逐字稿校对 + AI 深度复盘报告 */}
        <div className="flex min-w-0 flex-col gap-5">
          {!selected ? (
            <Card className="flex flex-col items-center justify-center gap-3 px-6 py-20 text-center">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-blue-50 text-blue-600">
                <IconWaveform className="h-7 w-7" />
              </div>
              <h3 className="text-base font-semibold text-slate-900">选择或新建一场实战录音</h3>
              <p className="max-w-md text-xs leading-6 text-slate-500">
                OfferBuddy 将为你提取真实面试官提问、定位表达漏洞、生成「高分重构示范话术」，并直接衔接下一场针对性模拟面试。
              </p>
            </Card>
          ) : (
            <>
              <Card className="p-6">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-lg font-bold text-slate-900">{selected.title}</h2>
                      <Badge tone="sky">{SOURCE_LABELS[selected.source] || selected.source}</Badge>
                      {selected.interview_round ? <Badge tone="zinc">{selected.interview_round}</Badge> : null}
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {[selected.company, selected.target_role, selected.duration_seconds ? `时长 ${fmtTime(selected.duration_seconds)}` : ""]
                        .filter(Boolean)
                        .join(" · ") || "实战面试记录"}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {selected.has_audio ? (
                      <Link href={`/minutes/${selected.id}/replay`} className={btnCls("secondary", "sm")}>逐题回放</Link>
                    ) : null}
                    {selected.has_audio ? (
                      <button
                        type="button"
                        disabled={transcribing}
                        onClick={() => void runTranscribe(selected.id)}
                        className={btnCls("secondary", "sm")}
                      >
                        {transcribing ? "转写中…" : selected.transcript ? "重新转写音频" : "语音转写为逐字稿"}
                      </button>
                    ) : null}
                    <button
                      type="button"
                      disabled={analyzing || !editTranscript.trim()}
                      onClick={() => void runAnalyze(selected.id)}
                      className={btnCls("primary", "sm")}
                    >
                      <IconSparkles className="h-3.5 w-3.5" />
                      {analyzing ? "AI 深度复盘中…" : analysis ? "重新生成 AI 复盘" : "生成 AI 实战复盘"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void deleteRecording(selected.id)}
                      className={btnCls("ghost", "sm", "text-rose-600 hover:bg-rose-50 hover:text-rose-700")}
                    >
                      删除
                    </button>
                  </div>
                </div>

                {audioBlobUrl ? (
                  <div className="mt-4 rounded-2xl border border-blue-100 bg-blue-50/40 p-3">
                    <audio controls src={audioBlobUrl} className="w-full" />
                  </div>
                ) : null}

                <div className="mt-4">
                  <div className="mb-1.5 flex items-center justify-between">
                    <label className="text-xs font-semibold text-slate-700">
                      面试对话逐字稿（可人工校对技术术语后重新分析）
                    </label>
                    {editTranscript !== (selected.transcript || "") ? (
                      <button
                        type="button"
                        disabled={savingTranscript}
                        onClick={() => void saveTranscriptEdits()}
                        className="cursor-pointer rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                      >
                        {savingTranscript ? "保存中…" : "保存文本修改"}
                      </button>
                    ) : null}
                  </div>
                  <textarea
                    rows={5}
                    value={editTranscript}
                    onChange={(e) => setEditTranscript(e.target.value)}
                    placeholder="暂无转写文本。点击上方「语音转写为逐字稿」，或直接粘贴钉钉闪记转写内容…"
                    className="w-full rounded-2xl border border-slate-200/90 bg-slate-50/60 p-3.5 text-sm leading-6 text-slate-800 outline-none transition focus:border-blue-400 focus:bg-white focus:ring-2 focus:ring-blue-500/20"
                  />
                </div>
              </Card>

              {/* AI 实战复盘报告呈现 */}
              {analysis ? (
                <div className="flex flex-col gap-5 animate-fade-up">
                  {/* 总分 + 总评 + 五维评分 */}
                  <Card className="overflow-hidden border-blue-200/80 p-6">
                    <div className="grid gap-6 md:grid-cols-[200px_1fr]">
                      <div className="flex flex-col items-center justify-center rounded-2xl bg-gradient-to-br from-blue-600 via-indigo-600 to-sky-500 p-5 text-white shadow-[0_12px_30px_-10px_rgba(37,99,235,0.55)]">
                        <span className="text-[11px] font-medium tracking-widest text-blue-100">综合复盘评分</span>
                        <div className="mt-2 text-5xl font-bold tabular-nums">{analysis.overall_score}</div>
                        <span className="mt-2 rounded-full bg-white/20 px-3 py-0.5 text-xs font-semibold backdrop-blur-sm">
                          评级 {analysis.grade || "-"}
                        </span>
                      </div>

                      <div className="flex flex-col justify-between gap-4">
                        <div>
                          <div className="text-xs font-semibold tracking-wider text-blue-600">AI 面试教练总评</div>
                          <p className="mt-1.5 text-sm leading-7 text-slate-800">{analysis.summary}</p>
                          {analysis.interviewer_style ? (
                            <p className="mt-2 text-xs text-slate-500">
                              <strong className="text-slate-700">面试官风格画像：</strong>
                              {analysis.interviewer_style}
                            </p>
                          ) : null}
                        </div>

                        {analysis.dimensions?.length ? (
                          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                            {analysis.dimensions.map((d) => (
                              <div key={d.name} className="rounded-xl border border-slate-100 bg-slate-50/75 p-3">
                                <div className="flex items-center justify-between text-xs font-semibold text-slate-800">
                                  <span>{d.name}</span>
                                  <span className="text-blue-700 tabular-nums">{d.score}</span>
                                </div>
                                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                                  <div
                                    className="h-full rounded-full bg-gradient-to-r from-blue-600 to-cyan-400"
                                    style={{ width: `${Math.max(0, Math.min(100, d.score))}%` }}
                                  />
                                </div>
                                <p className="mt-1.5 text-[11px] leading-4 text-slate-500">{d.comment}</p>
                              </div>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </Card>

                  {/* 亮点 vs 核心短板 */}
                  <div className="grid gap-4 md:grid-cols-2">
                    <Card className="border-emerald-200/70 bg-emerald-50/35 p-5">
                      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-emerald-800">
                        <IconCheck className="h-4 w-4 text-emerald-600" />
                        本场高光表现
                      </h3>
                      <ul className="mt-3 space-y-2 text-xs leading-6 text-slate-700">
                        {(analysis.highlights || []).map((h, i) => (
                          <li key={i} className="flex gap-2">
                            <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
                            <span>{h}</span>
                          </li>
                        ))}
                      </ul>
                    </Card>

                    <Card className="border-amber-200/70 bg-amber-50/35 p-5">
                      <h3 className="text-sm font-semibold text-amber-800">急需补齐的核心短板</h3>
                      <ul className="mt-3 space-y-2 text-xs leading-6 text-slate-700">
                        {(analysis.gaps || []).map((g, i) => (
                          <li key={i} className="flex gap-2">
                            <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                            <span>{g}</span>
                          </li>
                        ))}
                      </ul>
                    </Card>
                  </div>

                  {/* 逐题深度拆解 + 高分重构话术 */}
                  {analysis.qa_items?.length ? (
                    <div className="flex flex-col gap-4">
                      <h3 className="text-base font-bold text-slate-900">
                        逐题拆解与高分重构话术（{analysis.qa_items.length} 题）
                      </h3>
                      {analysis.qa_items.map((qa, idx) => (
                        <Card key={idx} className="p-5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-blue-100 text-xs font-bold text-blue-700">
                                {qa.index || idx + 1}
                              </span>
                              <Badge tone="sky">{qa.topic || "技术问答"}</Badge>
                            </div>
                            <Badge tone={scoreTone(qa.score)}>本题 {qa.score} 分</Badge>
                          </div>
                          <h4 className="mt-2.5 text-sm font-semibold leading-6 text-slate-900">{qa.question}</h4>
                          <p className="mt-2 text-xs leading-6 text-slate-600">
                            <strong className="text-slate-700">你的回答要点：</strong>
                            {qa.candidate_answer_summary}
                          </p>

                          <div className="mt-3 grid gap-3 sm:grid-cols-2">
                            {qa.strengths?.length ? (
                              <div className="rounded-xl bg-emerald-50/60 p-3 text-xs leading-5 text-emerald-900">
                                <div className="font-semibold text-emerald-700">做得好的点</div>
                                <ul className="mt-1 list-disc space-y-1 pl-4">
                                  {qa.strengths.map((s, i) => (
                                    <li key={i}>{s}</li>
                                  ))}
                                </ul>
                              </div>
                            ) : null}
                            {qa.issues?.length ? (
                              <div className="rounded-xl bg-rose-50/60 p-3 text-xs leading-5 text-rose-900">
                                <div className="font-semibold text-rose-700">失分点 / 可改进</div>
                                <ul className="mt-1 list-disc space-y-1 pl-4">
                                  {qa.issues.map((s, i) => (
                                    <li key={i}>{s}</li>
                                  ))}
                                </ul>
                              </div>
                            ) : null}
                          </div>

                          {qa.better_answer ? (
                            <div className="mt-3 rounded-2xl border border-blue-200/80 bg-gradient-to-r from-blue-50/75 via-indigo-50/50 to-cyan-50/65 p-4">
                              <div className="text-xs font-semibold text-blue-700">高分重构示范话术</div>
                              <p className="mt-1.5 whitespace-pre-wrap text-xs leading-6 text-slate-800">
                                {qa.better_answer}
                              </p>
                            </div>
                          ) : null}
                        </Card>
                      ))}
                    </div>
                  ) : null}

                  {/* 下轮追问预警 + 下一步行动 */}
                  <Card className="p-6">
                    <div className="grid gap-6 md:grid-cols-2">
                      <div>
                        <h3 className="text-sm font-semibold text-slate-900">下轮高频追问预警</h3>
                        <ol className="mt-3 list-decimal space-y-2 pl-4 text-xs leading-6 text-slate-600">
                          {(analysis.followup_risks || []).map((q, i) => (
                            <li key={i}>{q}</li>
                          ))}
                        </ol>
                      </div>
                      <div>
                        <h3 className="text-sm font-semibold text-slate-900">下一步针对性提升计划</h3>
                        <div className="mt-3 space-y-2.5">
                          {(analysis.next_actions || []).map((a, i) => (
                            <div key={i} className="rounded-xl border border-slate-100 bg-slate-50/80 p-3">
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-semibold text-slate-900">{a.title}</span>
                                {a.focus_topic ? <Badge tone="sky">{a.focus_topic}</Badge> : null}
                              </div>
                              <p className="mt-1 text-xs leading-5 text-slate-600">{a.detail}</p>
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                      <span className="text-xs text-slate-500">
                        复盘只是开始——立刻用 OfferBuddy 模拟面试把暴露出的薄弱点练透！
                      </span>
                      <Link href="/interview/new" className={btnCls("primary", "md")}>
                        针对薄弱项发起模拟面试
                        <IconArrowRight className="h-4 w-4" />
                      </Link>
                    </div>
                  </Card>
                </div>
              ) : null}
            </>
          )}
        </div>
      </div>

      <p className="text-center text-[11px] text-slate-400">
        隐私提示：实战面试录音与转写内容仅用于个人学习复盘，保存在你的私有空间并支持随时删除，请遵守面试双方的保密约定。
      </p>
    </div>
  );
}
