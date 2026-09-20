"use client";

import React, { useEffect, useState } from "react";
import { fetchApi, API_BASE } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";
import {
  Settings,
  RefreshCw,
  Database,
  Activity,
  Search,
  Edit3,
  Save,
  Trash2,
  Zap,
  Bot,
  Tag,
  AlertTriangle,
  CheckCircle,
  Clock,
  HardDrive,
  Music,
  Download,
  FileSpreadsheet,
  FileCode,
} from "lucide-react";

type Tab = "llm" | "audio" | "metadata" | "database" | "danger";

const TABS: { id: Tab; label: string; icon: React.ReactNode; danger?: boolean }[] = [
  { id: "llm", label: "AI & LLM", icon: <Bot size={15} /> },
  { id: "audio", label: "Audio Engine", icon: <Activity size={15} /> },
  { id: "metadata", label: "Metadata", icon: <Tag size={15} /> },
  { id: "database", label: "Database", icon: <Database size={15} /> },
  { id: "danger", label: "Danger Zone", icon: <AlertTriangle size={15} />, danger: true },
];

export default function AdminPage() {
  const { syncAndRefreshCache } = usePlayer();
  const [activeTab, setActiveTab] = useState<Tab>("llm");
  const [health, setHealth] = useState<any>(null);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [backups, setBackups] = useState<string[]>([]);
  const [selectedBackup, setSelectedBackup] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [toastMsg, setToastMsg] = useState<{ text: string; type: "success" | "error" } | null>(null);

  // Matrix Filter States
  const [matrixSearch, setMatrixSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");

  // Song Metadata Editor State
  const [selectedTrackId, setSelectedTrackId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState({
    clean_title: "",
    primary_artist: "",
    composer: "",
    language: "",
    genre: "",
    era_decade: "",
    track_type: "original",
    bpm: 120.0,
    camelot_key: "",
    musical_key: "",
  });

  // LLM Provider Settings State
  const [llmSettings, setLlmSettings] = useState<any>(null);
  const [selectedProvider, setSelectedProvider] = useState("gemini");
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [groqKeyInput, setGroqKeyInput] = useState("");
  const [openaiKeyInput, setOpenaiKeyInput] = useState("");
  const [savingLlm, setSavingLlm] = useState(false);

  // Audio Signal Progress State
  const [analysisProgress, setAnalysisProgress] = useState<{
    active: boolean;
    current: number;
    total: number;
    current_track_title: string;
    status: string;
  } | null>(null);
  const [analyzing, setAnalyzing] = useState(false);

  const showToast = (text: string, type: "success" | "error" = "success") => {
    setToastMsg({ text, type });
    setTimeout(() => setToastMsg(null), 4000);
  };

  const loadLlmSettings = async () => {
    try {
      const data = await fetchApi<any>("/admin/llm-settings");
      setLlmSettings(data);
      if (data?.active_provider) setSelectedProvider(data.active_provider);
    } catch (err) {
      console.error("Failed to load LLM settings:", err);
    }
  };

  const handleSaveLlmSettings = async () => {
    setSavingLlm(true);
    try {
      await fetchApi<any>("/admin/llm-settings", {
        method: "POST",
        body: JSON.stringify({
          provider: selectedProvider,
          gemini_api_key: geminiKeyInput.trim() || undefined,
          groq_api_key: groqKeyInput.trim() || undefined,
          openai_api_key: openaiKeyInput.trim() || undefined,
        }),
      });
      showToast(`Switched to ${selectedProvider.toUpperCase()} successfully!`);
      loadLlmSettings();
    } catch (err: any) {
      showToast(`Error: ${err.message}`, "error");
    } finally {
      setSavingLlm(false);
    }
  };

  const loadData = async () => {
    try {
      const [hRes, bRes, tRes] = await Promise.all([
        fetchApi<any>("/admin/health"),
        fetchApi<any>("/admin/database/backups"),
        fetchApi<any>("/library/tracks"),
      ]);
      setHealth(hRes);
      setBackups(bRes.backups || []);
      if (bRes.backups && bRes.backups.length > 0) setSelectedBackup(bRes.backups[0]);
      const loadedTracks = tRes.tracks || [];
      setTracks(loadedTracks);
      if (loadedTracks.length > 0 && !selectedTrackId) selectTrackForEdit(loadedTracks[0]);
      loadLlmSettings();
    } catch (err) {
      console.error("Failed to load admin data:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { loadData(); }, []);

  useEffect(() => {
    let interval: any = null;
    const fetchProgress = async () => {
      try {
        const prog = await fetchApi<any>("/admin/audio-signal/progress");
        setAnalysisProgress(prog);
        if (prog?.active) {
          setAnalyzing(true);
          loadData();
        } else if (analyzing && !prog?.active) {
          setAnalyzing(false);
          loadData();
        }
      } catch (err) {
        console.error("Failed to fetch analysis progress:", err);
      }
    };
    fetchProgress();
    interval = setInterval(fetchProgress, 800);
    return () => clearInterval(interval);
  }, [analyzing]);

  const selectTrackForEdit = (t: Track) => {
    setSelectedTrackId(t.track_id);
    setEditForm({
      clean_title: t.clean_title || "",
      primary_artist: t.primary_artist || "",
      composer: t.composer || "",
      language: t.language || "",
      genre: t.genre || "",
      era_decade: t.era_decade || "",
      track_type: (t as any).track_type || "original",
      bpm: t.bpm || 120.0,
      camelot_key: t.camelot_key || "",
      musical_key: t.musical_key || "",
    });
  };

  const handleSaveMetadata = async () => {
    if (!selectedTrackId) return;
    try {
      await fetchApi(`/admin/tracks/${selectedTrackId}`, {
        method: "PUT",
        body: JSON.stringify(editForm),
      });
      showToast(`Saved changes for Track #${selectedTrackId}`);
      loadData();
    } catch (err: any) {
      showToast(`Error: ${err.message}`, "error");
    }
  };

  const saveMetadataWithOverride = async (overrides: Partial<typeof editForm>) => {
    if (!selectedTrackId) return;
    const mergedForm = { ...editForm, ...overrides };
    try {
      await fetchApi(`/admin/tracks/${selectedTrackId}`, {
        method: "PUT",
        body: JSON.stringify(mergedForm),
      });
      setEditForm(mergedForm);
      showToast(`Saved changes for Track #${selectedTrackId}`);
      loadData();
    } catch (err: any) {
      showToast(`Error: ${err.message}`, "error");
    }
  };

  const triggerAction = async (endpoint: string, method = "POST", body?: any) => {
    try {
      const res = await fetchApi<any>(endpoint, {
        method,
        body: body ? JSON.stringify(body) : undefined,
      });
      showToast(res.message || "Operation completed!");
      loadData();
    } catch (err: any) {
      showToast(`Error: ${err.message}`, "error");
    }
  };

  const handleStartAudioAnalysis = async () => {
    setAnalyzing(true);
    try { await triggerAction("/admin/audio-signal/analyze", "POST", { force: false }); }
    catch (err) { console.error(err); }
  };

  const handleReAnalyzeAll = async () => {
    setAnalyzing(true);
    try { await triggerAction("/admin/audio-signal/analyze", "POST", { force: true }); }
    catch (err) { console.error(err); }
  };

  const handleDownloadCsv = () => {
    window.open(`${API_BASE}/admin/export/csv`, "_blank");
    showToast("Exporting library CSV...");
  };

  const handleDownloadJson = () => {
    window.open(`${API_BASE}/admin/export/json`, "_blank");
    showToast("Exporting library JSON...");
  };

  const filteredMatrixTracks = tracks.filter((t) => {
    if (statusFilter === "analyzed" && t.bpm === null) return false;
    if (statusFilter === "pending" && t.bpm !== null) return false;
    if (matrixSearch.trim()) {
      const s = matrixSearch.toLowerCase().trim();
      return (
        t.clean_title.toLowerCase().includes(s) ||
        (t.primary_artist && t.primary_artist.toLowerCase().includes(s)) ||
        (t.genre && t.genre.toLowerCase().includes(s))
      );
    }
    return true;
  });

  if (loading) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="flex items-center gap-3 text-zinc-500 text-sm">
          <div className="w-4 h-4 border-2 border-emerald-500 border-t-transparent rounded-full animate-spin" />
          Loading System Hub...
        </div>
      </div>
    );
  }

  const coveragePct = health?.coverage_percent || 0;

  return (
    <div className="max-w-6xl mx-auto pb-16 space-y-5">

      {/* ── Global Toast ── */}
      {toastMsg && (
        <div
          className={`fixed top-5 right-5 z-50 px-5 py-3 rounded-xl text-xs font-bold shadow-2xl border backdrop-blur-lg animate-in slide-in-from-right-5 fade-in ${
            toastMsg.type === "error"
              ? "bg-red-950/80 border-red-500/40 text-red-300"
              : "bg-emerald-950/80 border-emerald-500/40 text-emerald-300"
          }`}
        >
          {toastMsg.type === "error" ? "❌" : "✅"} {toastMsg.text}
        </div>
      )}

      {/* ── Page Header ── */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-zinc-900 border border-zinc-800 flex items-center justify-center">
            <Settings size={18} className="text-emerald-400" />
          </div>
          <div>
            <h1 className="text-xl font-extrabold text-white tracking-tight">Admin & System</h1>
            <p className="text-[11px] text-zinc-500">Manage AI, audio engine, metadata, database & data exports</p>
          </div>
        </div>

        {/* Quick Export Actions */}
        <div className="flex items-center gap-2">
          <button
            onClick={handleDownloadCsv}
            className="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 text-xs font-bold flex items-center gap-1.5 transition-all cursor-pointer shadow-sm hover:scale-[1.02]"
            title="Download full library metadata as CSV"
          >
            <FileSpreadsheet size={14} />
            <span>Export CSV</span>
          </button>
          <button
            onClick={handleDownloadJson}
            className="px-3 py-1.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-300 hover:text-white text-xs font-semibold flex items-center gap-1.5 transition-all cursor-pointer"
            title="Download full library metadata as JSON"
          >
            <FileCode size={14} />
            <span>Export JSON</span>
          </button>
        </div>
      </div>

      {/* ── Always-Visible Health Strip ── */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {[
          { label: "Total Tracks", value: health?.track_count || 0, icon: <Music size={13} />, color: "text-white" },
          { label: "Analyzed", value: health?.analyzed_tracks || 0, icon: <CheckCircle size={13} />, color: "text-emerald-400" },
          { label: "Pending", value: health?.pending_tracks || 0, icon: <Clock size={13} />, color: "text-amber-400" },
          { label: "Coverage", value: `${coveragePct}%`, icon: <Activity size={13} />, color: coveragePct >= 80 ? "text-emerald-400" : "text-amber-400" },
        ].map((s) => (
          <div key={s.label} className="px-4 py-3 rounded-xl bg-zinc-900/70 border border-zinc-800/80 flex items-center gap-3">
            <span className={`${s.color} opacity-70`}>{s.icon}</span>
            <div>
              <div className={`text-base font-black ${s.color}`}>{s.value}</div>
              <div className="text-[10px] text-zinc-500 uppercase font-semibold">{s.label}</div>
            </div>
          </div>
        ))}
      </div>

      {/* ── Main Layout: Sidebar + Content ── */}
      <div className="flex gap-5 items-start">

        {/* ── Sidebar ── */}
        <nav className="w-44 shrink-0 space-y-1 sticky top-4">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`w-full flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl text-xs font-semibold transition-all cursor-pointer text-left ${
                activeTab === tab.id
                  ? tab.danger
                    ? "bg-red-500/15 border border-red-500/30 text-red-400 shadow-sm"
                    : "bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 shadow-sm"
                  : tab.danger
                    ? "text-red-500/70 hover:text-red-400 hover:bg-red-500/8 border border-transparent"
                    : "text-zinc-400 hover:text-white hover:bg-zinc-800/60 border border-transparent"
              }`}
            >
              <span className={activeTab === tab.id ? (tab.danger ? "text-red-400" : "text-emerald-400") : ""}>{tab.icon}</span>
              {tab.label}
              {tab.id === "audio" && (analyzing || analysisProgress?.active) && (
                <span className="ml-auto w-1.5 h-1.5 rounded-full bg-cyan-400 animate-pulse" />
              )}
              {tab.id === "danger" && (
                <span className="ml-auto text-[9px] px-1.5 py-0.5 rounded bg-red-500/20 text-red-400 font-bold">!</span>
              )}
            </button>
          ))}
        </nav>

        {/* ── Tab Content Panel ── */}
        <div className="flex-1 min-w-0 space-y-5">

          {/* ════════════════════════════════ TAB: AI & LLM ════════════════════════════════ */}
          {activeTab === "llm" && (
            <div className="space-y-5">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-bold text-white flex items-center gap-2"><Bot size={16} className="text-amber-400" /> AI & LLM Provider</h2>
                  <p className="text-[11px] text-zinc-500 mt-0.5">Choose the AI that powers metadata enrichment, title parsing, and natural language search.</p>
                </div>
                <span className="text-[10px] px-2.5 py-1 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-300 font-mono font-bold shrink-0">
                  Active: {selectedProvider.toUpperCase()}
                </span>
              </div>

              {/* Provider Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {/* Gemini */}
                <div
                  onClick={() => setSelectedProvider("gemini")}
                  className={`p-4 rounded-xl border cursor-pointer transition-all ${
                    selectedProvider === "gemini"
                      ? "bg-emerald-950/30 border-emerald-500 ring-1 ring-emerald-500/30"
                      : "bg-zinc-900/60 border-zinc-800 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-bold text-white">Google Gemini 1.5 Flash</span>
                    <span className="text-[9px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-bold shrink-0">FREE</span>
                  </div>
                  <p className="text-[11px] text-zinc-400 mt-1.5">1,500 free requests/day via Google AI Studio.</p>
                  <div className="mt-3 flex items-center justify-between text-[10px] font-mono">
                    <span className="text-emerald-400 font-bold">$0.00 / day</span>
                    <span className={llmSettings?.providers?.gemini?.has_key ? "text-emerald-400" : "text-zinc-600"}>
                      {llmSettings?.providers?.gemini?.has_key ? "✓ Key Set" : "No Key"}
                    </span>
                  </div>
                </div>

                {/* Groq */}
                <div
                  onClick={() => setSelectedProvider("groq")}
                  className={`p-4 rounded-xl border cursor-pointer transition-all ${
                    selectedProvider === "groq"
                      ? "bg-amber-950/30 border-amber-500 ring-1 ring-amber-500/30"
                      : "bg-zinc-900/60 border-zinc-800 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-bold text-white">Groq Llama 3</span>
                    <span className="text-[9px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 font-bold shrink-0">FREE</span>
                  </div>
                  <p className="text-[11px] text-zinc-400 mt-1.5">Ultra-fast Llama 3 inference on LPU chips.</p>
                  <div className="mt-3 flex items-center justify-between text-[10px] font-mono">
                    <span className="text-amber-400 font-bold">$0.00 / day</span>
                    <span className={llmSettings?.providers?.groq?.has_key ? "text-emerald-400" : "text-zinc-600"}>
                      {llmSettings?.providers?.groq?.has_key ? "✓ Key Set" : "No Key"}
                    </span>
                  </div>
                </div>

                {/* OpenAI */}
                <div
                  onClick={() => setSelectedProvider("openai")}
                  className={`p-4 rounded-xl border cursor-pointer transition-all ${
                    selectedProvider === "openai"
                      ? "bg-purple-950/30 border-purple-500 ring-1 ring-purple-500/30"
                      : "bg-zinc-900/60 border-zinc-800 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-bold text-white">OpenAI GPT-4o Mini</span>
                    <span className="text-[9px] px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 font-bold shrink-0">PAID</span>
                  </div>
                  <p className="text-[11px] text-zinc-400 mt-1.5">Commercial API key required ($0.15/1M tokens).</p>
                  <div className="mt-3 flex items-center justify-between text-[10px] font-mono">
                    <span className="text-purple-300 font-bold">~$0.0001/req</span>
                    <span className={llmSettings?.providers?.openai?.has_key ? "text-emerald-400" : "text-zinc-600"}>
                      {llmSettings?.providers?.openai?.has_key ? "✓ Key Set" : "No Key"}
                    </span>
                  </div>
                </div>
              </div>

              {/* API Key Input */}
              <div className="p-5 rounded-xl bg-zinc-900/60 border border-zinc-800 space-y-3">
                <p className="text-[11px] font-bold text-zinc-400 uppercase tracking-wider">API Key for {selectedProvider.toUpperCase()}</p>
                {selectedProvider === "gemini" && (
                  <input
                    type="password"
                    placeholder={llmSettings?.providers?.gemini?.has_key ? "•••••••••••••• (key saved)" : "Paste Gemini API Key (AIzaSy...)"}
                    value={geminiKeyInput}
                    onChange={(e) => setGeminiKeyInput(e.target.value)}
                    className="w-full px-4 py-2.5 bg-zinc-950 border border-zinc-700 rounded-xl text-xs text-white placeholder-zinc-600 focus:outline-none focus:border-emerald-500/60 transition-colors"
                  />
                )}
                {selectedProvider === "groq" && (
                  <input
                    type="password"
                    placeholder={llmSettings?.providers?.groq?.has_key ? "•••••••••••••• (key saved)" : "Paste Groq API Key (gsk_...)"}
                    value={groqKeyInput}
                    onChange={(e) => setGroqKeyInput(e.target.value)}
                    className="w-full px-4 py-2.5 bg-zinc-950 border border-zinc-700 rounded-xl text-xs text-white placeholder-zinc-600 focus:outline-none focus:border-amber-500/60 transition-colors"
                  />
                )}
                {selectedProvider === "openai" && (
                  <input
                    type="password"
                    placeholder={llmSettings?.providers?.openai?.has_key ? "•••••••••••••• (key saved)" : "Paste OpenAI API Key (sk-...)"}
                    value={openaiKeyInput}
                    onChange={(e) => setOpenaiKeyInput(e.target.value)}
                    className="w-full px-4 py-2.5 bg-zinc-950 border border-zinc-700 rounded-xl text-xs text-white placeholder-zinc-600 focus:outline-none focus:border-purple-500/60 transition-colors"
                  />
                )}
                <button
                  onClick={handleSaveLlmSettings}
                  disabled={savingLlm}
                  className="w-full py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-black font-bold text-xs flex items-center justify-center gap-2 shadow-lg transition-all cursor-pointer disabled:opacity-50"
                >
                  {savingLlm ? <RefreshCw size={14} className="animate-spin" /> : <Zap size={14} />}
                  Save & Activate {selectedProvider.toUpperCase()}
                </button>
              </div>
            </div>
          )}

          {/* ════════════════════════════════ TAB: AUDIO ENGINE ════════════════════════════════ */}
          {activeTab === "audio" && (
            <div className="space-y-5">
              <div>
                <h2 className="text-sm font-bold text-white flex items-center gap-2"><Activity size={16} className="text-cyan-400" /> Audio Signal Engine</h2>
                <p className="text-[11px] text-zinc-500 mt-0.5">Extract BPM, Camelot Wheel Keys, LUFS Loudness, and Spectral Centroid from your library.</p>
              </div>

              {/* Coverage Progress Bar */}
              <div className="p-4 rounded-xl bg-zinc-900/60 border border-zinc-800 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-zinc-300">Library Coverage</span>
                  <span className="font-black text-emerald-400">{coveragePct}%</span>
                </div>
                <div className="w-full h-2 bg-zinc-800 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-emerald-600 to-emerald-400 rounded-full transition-all duration-500"
                    style={{ width: `${coveragePct}%` }}
                  />
                </div>
                <div className="flex justify-between text-[10px] text-zinc-500 font-mono">
                  <span>{health?.analyzed_tracks || 0} analyzed</span>
                  <span>{health?.pending_tracks || 0} pending</span>
                </div>
              </div>

              {/* Live Analysis Progress */}
              {(analyzing || analysisProgress?.active) && (
                <div className="p-4 rounded-xl bg-cyan-950/30 border border-cyan-500/30 space-y-2">
                  <div className="flex items-center justify-between text-xs font-bold text-cyan-300">
                    <span className="flex items-center gap-2">
                      <div className="w-3 h-3 border-2 border-cyan-400 border-t-transparent rounded-full animate-spin" />
                      Analyzing ({analysisProgress?.current || 0} / {analysisProgress?.total || health?.pending_tracks || 0})
                    </span>
                    <span className="font-mono text-cyan-400">
                      {Math.round(((analysisProgress?.current || 0) / (analysisProgress?.total || 1)) * 100)}%
                    </span>
                  </div>
                  <div className="w-full h-2 bg-zinc-900 rounded-full overflow-hidden">
                    <div
                      style={{ width: `${Math.min(100, Math.round(((analysisProgress?.current || 0) / (analysisProgress?.total || 1)) * 100))}%` }}
                      className="h-full bg-gradient-to-r from-cyan-500 to-emerald-400 rounded-full transition-all duration-300"
                    />
                  </div>
                  <p className="text-[10px] font-mono text-zinc-400 truncate">⚡ {analysisProgress?.status || "Extracting BPM & Camelot Keys..."}</p>
                </div>
              )}

              {/* Action Buttons */}
              <div className="grid grid-cols-2 gap-3">
                <button
                  onClick={handleStartAudioAnalysis}
                  disabled={analyzing || health?.pending_tracks === 0}
                  className="py-2.5 px-4 rounded-xl bg-cyan-500/10 hover:bg-cyan-500/20 border border-cyan-500/30 text-cyan-400 font-bold text-xs transition-all cursor-pointer disabled:opacity-40 flex items-center justify-center gap-2"
                >
                  {analyzing ? <RefreshCw size={13} className="animate-spin" /> : <Zap size={13} />}
                  {analyzing ? `Analyzing ${analysisProgress?.current || 0}/${analysisProgress?.total || "…"}` : `⚡ Analyze Pending (${health?.pending_tracks || 0})`}
                </button>
                <button
                  onClick={handleReAnalyzeAll}
                  disabled={analyzing}
                  className="py-2.5 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-300 font-semibold text-xs transition-all cursor-pointer disabled:opacity-40"
                >
                  🔄 Force Re-Analyze All
                </button>
                <button
                  onClick={() => triggerAction("/admin/reenrich", "POST", { incomplete_only: true })}
                  className="py-2.5 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-300 font-semibold text-xs transition-all cursor-pointer"
                >
                  🏷️ Harvest Missing Tags
                </button>
                <button
                  onClick={() => triggerAction("/admin/reenrich", "POST", { incomplete_only: false })}
                  className="py-2.5 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-300 font-semibold text-xs transition-all cursor-pointer"
                >
                  🎵 Re-harvest All Tags
                </button>
              </div>

              {/* Signal Matrix Table */}
              <div className="space-y-3">
                <div className="flex flex-col sm:flex-row items-center gap-3">
                  <div className="relative flex-1 w-full">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500" size={13} />
                    <input
                      type="text"
                      placeholder="Filter by title, artist, genre..."
                      value={matrixSearch}
                      onChange={(e) => setMatrixSearch(e.target.value)}
                      className="w-full pl-8 pr-3 py-2 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white placeholder-zinc-600 focus:outline-none focus:border-emerald-500/50"
                    />
                  </div>
                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-zinc-300 focus:outline-none shrink-0"
                  >
                    <option value="all">All Tracks</option>
                    <option value="analyzed">🟢 Analyzed</option>
                    <option value="pending">🟡 Pending</option>
                  </select>
                </div>
                <p className="text-[10px] text-zinc-500 font-mono">
                  Showing <strong className="text-white">{filteredMatrixTracks.length}</strong> of <strong className="text-white">{tracks.length}</strong> tracks
                </p>
                <div className="overflow-x-auto rounded-xl border border-zinc-800 max-h-80 overflow-y-auto">
                  <table className="w-full text-left text-xs border-collapse font-mono">
                    <thead>
                      <tr className="border-b border-zinc-800 text-zinc-500 uppercase text-[10px] bg-zinc-900/90 sticky top-0">
                        <th className="p-2.5">Status</th>
                        <th className="p-2.5">Title</th>
                        <th className="p-2.5">Artist</th>
                        <th className="p-2.5">BPM</th>
                        <th className="p-2.5">Camelot</th>
                        <th className="p-2.5">Key</th>
                        <th className="p-2.5">Loudness</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-800/50 text-zinc-300">
                      {filteredMatrixTracks.map((t) => {
                        const isAnalyzed = t.bpm !== null;
                        return (
                          <tr
                            key={t.track_id}
                            onClick={() => { selectTrackForEdit(t); setActiveTab("metadata"); }}
                            className="hover:bg-zinc-800/60 cursor-pointer transition-colors group"
                            title="Click to edit metadata"
                          >
                            <td className="p-2.5">
                              {isAnalyzed
                                ? <span className="flex items-center gap-1 text-emerald-400"><span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />Done</span>
                                : <span className="flex items-center gap-1 text-amber-400"><span className="w-1.5 h-1.5 rounded-full bg-amber-400" />Pending</span>
                              }
                            </td>
                            <td className="p-2.5 font-semibold text-white max-w-[160px] truncate group-hover:text-emerald-400 transition-colors">{t.clean_title}</td>
                            <td className="p-2.5 text-zinc-400 max-w-[100px] truncate">{t.primary_artist || "—"}</td>
                            <td className="p-2.5 text-emerald-400 font-bold">{t.bpm ? t.bpm.toFixed(1) : "—"}</td>
                            <td className="p-2.5 text-cyan-400">{t.camelot_key || "—"}</td>
                            <td className="p-2.5 text-zinc-300">{t.musical_key || "—"}</td>
                            <td className="p-2.5 text-zinc-400">{t.loudness_lufs ? `${t.loudness_lufs.toFixed(1)} dB` : "—"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <p className="text-[10px] text-zinc-600 italic">💡 Click any track row to jump to Metadata Editor</p>
              </div>
            </div>
          )}

          {/* ════════════════════════════════ TAB: METADATA EDITOR ════════════════════════════════ */}
          {activeTab === "metadata" && (
            <div className="space-y-5">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-bold text-white flex items-center gap-2"><Tag size={16} className="text-emerald-400" /> Metadata Editor</h2>
                  <p className="text-[11px] text-zinc-500 mt-0.5">Edit track metadata, re-classify content types, or trigger enrichment pipelines.</p>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => triggerAction("/admin/reenrich", "POST", { incomplete_only: false })}
                    className="px-3 py-1.5 rounded-lg bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-400 font-semibold text-[11px] transition-all cursor-pointer"
                  >
                    🔄 Re-enrich Library
                  </button>
                  <button
                    onClick={() => triggerAction("/admin/clear-api-cache", "POST")}
                    className="px-3 py-1.5 rounded-lg bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-400 font-semibold text-[11px] transition-all cursor-pointer"
                  >
                    🧹 Clear Cache
                  </button>
                </div>
              </div>

              {/* Track Selector */}
              <div>
                <label className="text-[10px] font-bold text-zinc-500 uppercase tracking-wider">Select Track to Edit</label>
                <select
                  value={selectedTrackId || ""}
                  onChange={(e) => {
                    const t = tracks.find((tr) => tr.track_id === Number(e.target.value));
                    if (t) selectTrackForEdit(t);
                  }}
                  className="w-full mt-1.5 px-4 py-2.5 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white focus:outline-none focus:border-emerald-500/50"
                >
                  {tracks.map((t) => (
                    <option key={t.track_id} value={t.track_id}>
                      {t.clean_title} — {t.primary_artist || "Unknown"} (#{t.track_id})
                    </option>
                  ))}
                </select>
              </div>

              {/* Selected Track Quick-Actions */}
              {selectedTrackId && (
                <div className="flex gap-2 flex-wrap">
                  <span className="text-[10px] font-bold text-zinc-600 uppercase tracking-wider self-center">Quick:</span>
                  <button
                    onClick={() => saveMetadataWithOverride({ track_type: "non_music" })}
                    className="px-3 py-1.5 rounded-lg bg-red-500/10 hover:bg-red-500/20 border border-red-500/20 text-red-400 text-[11px] font-semibold cursor-pointer transition-all"
                  >
                    🚫 Flag Non-Music
                  </button>
                  <button
                    onClick={() => saveMetadataWithOverride({ track_type: "original" })}
                    className="px-3 py-1.5 rounded-lg bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/20 text-emerald-400 text-[11px] font-semibold cursor-pointer transition-all"
                  >
                    🎵 Mark as Music
                  </button>
                  <button
                    onClick={() => saveMetadataWithOverride({ track_type: "remix" })}
                    className="px-3 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 border border-zinc-700 text-zinc-300 text-[11px] font-semibold cursor-pointer transition-all"
                  >
                    🎛️ Mark as Remix
                  </button>
                </div>
              )}

              {/* Form Grid */}
              <div className="p-5 rounded-xl bg-zinc-900/60 border border-zinc-800 space-y-4">
                <div className="flex items-center gap-2 text-zinc-300 text-xs font-bold">
                  <Edit3 size={14} className="text-emerald-400" />
                  Editing: <span className="text-emerald-400">{editForm.clean_title || "Select a track above"}</span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {/* Left column */}
                  <div className="space-y-3">
                    {[
                      { label: "Clean Title", key: "clean_title", type: "text" },
                      { label: "Primary Artist", key: "primary_artist", type: "text" },
                      { label: "Composer", key: "composer", type: "text" },
                      { label: "Language", key: "language", type: "text" },
                      { label: "Genre", key: "genre", type: "text" },
                    ].map(({ label, key, type }) => (
                      <div key={key}>
                        <label className="text-[10px] font-bold text-zinc-500 uppercase">{label}</label>
                        <input
                          type={type}
                          value={(editForm as any)[key]}
                          onChange={(e) => setEditForm({ ...editForm, [key]: e.target.value })}
                          className="w-full mt-1 px-3 py-2 bg-zinc-950 border border-zinc-700/60 rounded-lg text-xs text-white focus:outline-none focus:border-emerald-500/50 transition-colors"
                        />
                      </div>
                    ))}
                  </div>

                  {/* Right column */}
                  <div className="space-y-3">
                    <div>
                      <label className="text-[10px] font-bold text-zinc-500 uppercase">Era / Decade</label>
                      <input
                        type="text"
                        value={editForm.era_decade}
                        onChange={(e) => setEditForm({ ...editForm, era_decade: e.target.value })}
                        className="w-full mt-1 px-3 py-2 bg-zinc-950 border border-zinc-700/60 rounded-lg text-xs text-white focus:outline-none focus:border-emerald-500/50 transition-colors"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-zinc-500 uppercase">Content Type</label>
                      <select
                        value={editForm.track_type}
                        onChange={(e) => setEditForm({ ...editForm, track_type: e.target.value })}
                        className="w-full mt-1 px-3 py-2 bg-zinc-950 border border-zinc-700/60 rounded-lg text-xs text-white focus:outline-none"
                      >
                        <option value="original">original</option>
                        <option value="remix">remix</option>
                        <option value="podcast">podcast</option>
                        <option value="sports">sports</option>
                        <option value="vlog">vlog</option>
                        <option value="non_music">non_music</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-zinc-500 uppercase">BPM (Tempo)</label>
                      <input
                        type="number" step="0.1"
                        value={editForm.bpm}
                        onChange={(e) => setEditForm({ ...editForm, bpm: Number(e.target.value) })}
                        className="w-full mt-1 px-3 py-2 bg-zinc-950 border border-zinc-700/60 rounded-lg text-xs text-white focus:outline-none focus:border-emerald-500/50 transition-colors"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-zinc-500 uppercase">Camelot Key (e.g. 8A)</label>
                      <input
                        type="text"
                        value={editForm.camelot_key}
                        onChange={(e) => setEditForm({ ...editForm, camelot_key: e.target.value })}
                        className="w-full mt-1 px-3 py-2 bg-zinc-950 border border-zinc-700/60 rounded-lg text-xs text-white focus:outline-none focus:border-emerald-500/50 transition-colors"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-zinc-500 uppercase">Musical Key (e.g. A Minor)</label>
                      <input
                        type="text"
                        value={editForm.musical_key}
                        onChange={(e) => setEditForm({ ...editForm, musical_key: e.target.value })}
                        className="w-full mt-1 px-3 py-2 bg-zinc-950 border border-zinc-700/60 rounded-lg text-xs text-white focus:outline-none focus:border-emerald-500/50 transition-colors"
                      />
                    </div>
                  </div>
                </div>

                <div className="pt-2 border-t border-zinc-800">
                  <button
                    onClick={handleSaveMetadata}
                    className="px-6 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center gap-2 shadow-lg cursor-pointer transition-all"
                  >
                    <Save size={13} />
                    Save Metadata Changes
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* ════════════════════════════════ TAB: DATABASE ════════════════════════════════ */}
          {activeTab === "database" && (
            <div className="space-y-5">
              <div>
                <h2 className="text-sm font-bold text-white flex items-center gap-2"><Database size={16} className="text-amber-400" /> Database & Storage</h2>
                <p className="text-[11px] text-zinc-500 mt-0.5">Inspect storage health, run compaction, and manage database snapshots.</p>
              </div>

              {/* Metrics */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {[
                  { label: "DB File Size", value: `${health?.database_size_mb || 0} MB`, icon: <HardDrive size={14} />, color: "text-emerald-400" },
                  { label: "Album Covers", value: `${health?.covers_count || 0} files`, sub: `${health?.covers_size_mb || 0} MB`, color: "text-white" },
                  { label: "API Cache", value: `${health?.cached_api_rows || 0} rows`, color: "text-cyan-400" },
                  { label: "Playlists", value: health?.playlist_count || 0, color: "text-emerald-400" },
                ].map((m) => (
                  <div key={m.label} className="p-4 rounded-xl bg-zinc-900/60 border border-zinc-800">
                    <div className="text-[10px] font-bold text-zinc-500 uppercase">{m.label}</div>
                    <div className={`text-lg font-black mt-1 ${m.color}`}>{m.value}</div>
                    {m.sub && <div className="text-[10px] text-zinc-600">{m.sub}</div>}
                  </div>
                ))}
              </div>

              {/* Actions */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <button
                  onClick={() => triggerAction("/admin/database/vacuum", "POST")}
                  className="py-3 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-200 font-semibold text-xs transition-all cursor-pointer flex items-center justify-center gap-2"
                >
                  🛠️ Optimize & VACUUM Database
                </button>
                <button
                  onClick={() => triggerAction("/admin/database/backup", "POST")}
                  className="py-3 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-200 font-semibold text-xs transition-all cursor-pointer flex items-center justify-center gap-2"
                >
                  💾 Create Database Snapshot
                </button>
                <button
                  onClick={() => triggerAction("/admin/clear-api-cache", "POST")}
                  className="py-3 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-200 font-semibold text-xs transition-all cursor-pointer flex items-center justify-center gap-2"
                >
                  🧹 Clear API Query Cache
                </button>
                <button
                  onClick={() => triggerAction("/admin/sync-cache", "POST")}
                  className="py-3 px-4 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-200 font-semibold text-xs transition-all cursor-pointer flex items-center justify-center gap-2"
                >
                  🔄 Sync Player Cache
                </button>
              </div>

              {/* Data Export & Portability Section */}
              <div className="p-4 rounded-xl bg-gradient-to-r from-emerald-950/30 via-zinc-900/60 to-zinc-900/60 border border-emerald-500/30 space-y-3 shadow-lg">
                <div className="flex items-center justify-between gap-4 flex-wrap">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-lg bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center">
                      <FileSpreadsheet size={18} className="text-emerald-400" />
                    </div>
                    <div>
                      <h3 className="text-xs font-extrabold text-white">Export Complete Music Intelligence Dataset</h3>
                      <p className="text-[11px] text-zinc-400 mt-0.5">
                        Download all song metadata, AI tags, artist credits, BPM, Camelot keys, and LUFS measurements.
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleDownloadCsv}
                      className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center gap-1.5 shadow-[0_0_15px_rgba(16,185,129,0.3)] transition-all cursor-pointer hover:scale-[1.02]"
                    >
                      <Download size={13} />
                      <span>Download CSV (.csv)</span>
                    </button>
                    <button
                      onClick={handleDownloadJson}
                      className="px-4 py-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-700 text-zinc-200 text-xs font-semibold flex items-center gap-1.5 transition-all cursor-pointer hover:scale-[1.02]"
                    >
                      <FileCode size={13} />
                      <span>Download JSON</span>
                    </button>
                  </div>
                </div>
              </div>

              {/* Backups List */}
              {backups.length > 0 && (
                <div className="p-4 rounded-xl bg-zinc-900/60 border border-zinc-800 space-y-3">
                  <p className="text-[10px] font-bold text-zinc-500 uppercase tracking-wider">Available Snapshots ({backups.length})</p>
                  <div className="space-y-1 max-h-40 overflow-y-auto">
                    {backups.map((b) => (
                      <div key={b} className="flex items-center justify-between px-3 py-2 rounded-lg bg-zinc-950/60 border border-zinc-800/60">
                        <span className="text-[11px] font-mono text-zinc-300">{b}</span>
                        <span className="text-[10px] text-zinc-600">snapshot</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ════════════════════════════════ TAB: DANGER ZONE ════════════════════════════════ */}
          {activeTab === "danger" && (
            <div className="space-y-5">
              <div className="p-4 rounded-xl bg-red-950/30 border border-red-500/30 flex items-start gap-3">
                <AlertTriangle size={18} className="text-red-400 shrink-0 mt-0.5" />
                <div>
                  <h2 className="text-sm font-bold text-red-400">Danger Zone</h2>
                  <p className="text-[11px] text-zinc-400 mt-1">
                    Actions here are <strong className="text-red-400">permanent and irreversible</strong>. Configuration files and <code className="text-zinc-300">.env</code> settings are always safeguarded — only library data is affected.
                  </p>
                </div>
              </div>

              <div className="space-y-3">
                {/* Purge covers */}
                <div className="p-4 rounded-xl bg-zinc-900/60 border border-zinc-800 flex items-center justify-between gap-4">
                  <div>
                    <p className="text-xs font-bold text-white">🗑️ Purge Cover Art Cache</p>
                    <p className="text-[11px] text-zinc-500 mt-0.5">Delete all locally cached album cover images from <code>data/covers/</code>. They will be re-fetched on next load.</p>
                  </div>
                  <button
                    onClick={() => triggerAction("/admin/danger/purge-covers", "POST")}
                    className="shrink-0 px-4 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 border border-zinc-700 text-zinc-300 font-semibold text-xs cursor-pointer transition-all"
                  >
                    Purge Covers
                  </button>
                </div>

                {/* Clear Library */}
                <div className="p-4 rounded-xl bg-red-950/20 border border-red-500/30 flex items-center justify-between gap-4">
                  <div>
                    <p className="text-xs font-bold text-red-400">⚡ Clear Entire Music Library</p>
                    <p className="text-[11px] text-zinc-500 mt-0.5">Permanently deletes <strong className="text-white">all tracks, playlists, playlist associations, and cover art</strong> from the database. This cannot be undone.</p>
                  </div>
                  <button
                    onClick={() => {
                      if (confirm("⚠️ This will PERMANENTLY delete ALL tracks, playlists, and cover art.\n\nAre you absolutely sure? This cannot be undone.")) {
                        triggerAction("/admin/danger/purge-library", "POST");
                      }
                    }}
                    className="shrink-0 px-4 py-2 rounded-xl bg-red-500/20 hover:bg-red-500/40 border border-red-500/40 text-red-400 font-bold text-xs cursor-pointer transition-all"
                  >
                    Clear Library
                  </button>
                </div>
              </div>
            </div>
          )}

        </div>{/* end content panel */}
      </div>{/* end layout */}
    </div>
  );
}
