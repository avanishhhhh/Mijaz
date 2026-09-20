"use client";

import React, { useState, useEffect } from "react";
import { fetchApi } from "@/lib/api";
import { Download, RefreshCw, Terminal, CheckCircle, Zap, Radio, ShieldCheck } from "lucide-react";

export default function IngestionPage() {
  const [url, setUrl] = useState("");
  const [playlistName, setPlaylistName] = useState("");
  const [isImporting, setIsImporting] = useState(false);
  const [progress, setProgress] = useState(0);
  const [stage, setStage] = useState("Idle");
  const [logs, setLogs] = useState<string[]>([]);

  // Sync state
  const [syncStatus, setSyncStatus] = useState<any>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncMsg, setSyncMsg] = useState("");

  const loadSyncStatus = async () => {
    try {
      const data = await fetchApi<any>("/ingestion/sync/status");
      setSyncStatus(data);
    } catch (err) {
      console.error("Failed to load sync status:", err);
    }
  };

  useEffect(() => {
    loadSyncStatus();
    const interval = setInterval(loadSyncStatus, 15000);
    return () => clearInterval(interval);
  }, []);

  const handleStartImport = async () => {
    if (!url.trim()) return;
    setIsImporting(true);
    setProgress(5);
    setStage("Starting pipeline...");
    setLogs(["Submitting YouTube URL to ingestion pipeline..."]);

    try {
      await fetchApi("/ingestion/import", {
        method: "POST",
        body: JSON.stringify({ url: url.trim(), target_playlist_name: playlistName.trim() || undefined }),
      });

      // Connect to Server-Sent Events (SSE) stream
      const eventSource = new EventSource("http://localhost:8000/api/ingestion/stream");
      eventSource.onmessage = (event) => {
        const data = JSON.parse(event.data);
        setProgress(data.progress || 0);
        setStage(data.stage || "Processing...");
        if (data.new_logs && data.new_logs.length > 0) {
          setLogs((prev) => [...prev, ...data.new_logs]);
        }
        if (!data.active) {
          eventSource.close();
          setIsImporting(false);
          loadSyncStatus();
        }
      };
      eventSource.onerror = (err) => {
        console.error("SSE stream error:", err);
        eventSource.close();
        setIsImporting(false);
      };
    } catch (err: any) {
      console.error("Failed to trigger import:", err);
      setLogs((prev) => [...prev, `Error: ${err.message}`]);
      setIsImporting(false);
    }
  };

  const handleRunSyncNow = async () => {
    setIsSyncing(true);
    setSyncMsg("Checking and syncing external YouTube changes...");
    try {
      const res = await fetchApi<any>("/ingestion/sync/run", { method: "POST" });
      setSyncMsg(`Sync finished! ${res.result?.total_applied_changes || 0} changes applied across ${res.result?.synced_playlists || 0} mapped playlist(s).`);
      loadSyncStatus();
    } catch (err: any) {
      setSyncMsg(`Sync error: ${err.message}`);
    } finally {
      setIsSyncing(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      <div>
        <h1 className="text-2xl font-extrabold text-white tracking-tight flex items-center gap-2">
          <Download className="text-amber-400" size={24} />
          <span>YouTube Import & Sync Hub</span>
        </h1>
        <p className="text-xs text-zinc-400 mt-1">Import YouTube single tracks, playlists, or channel links with automated AI enrichment.</p>
      </div>

      {/* Auto-Sync Live Status Banner */}
      <div className="p-5 rounded-2xl glass-card border border-emerald-500/20 bg-emerald-950/10 space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="relative">
              <div className="w-3 h-3 rounded-full bg-emerald-400 animate-ping absolute top-0 left-0 opacity-75" />
              <div className="w-3 h-3 rounded-full bg-emerald-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-emerald-400 tracking-wide uppercase">Automatic Background Sync Active</span>
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-300 font-mono">Every 10 min</span>
              </div>
              <p className="text-[11px] text-zinc-400 mt-0.5">
                Changes made directly on YouTube (added/removed tracks) are automatically detected and pulled into PMIS.
              </p>
            </div>
          </div>

          <button
            onClick={handleRunSyncNow}
            disabled={isSyncing}
            className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center justify-center gap-2 transition-all cursor-pointer disabled:opacity-50 shrink-0"
          >
            {isSyncing ? <RefreshCw size={14} className="animate-spin" /> : <Zap size={14} />}
            <span>{isSyncing ? "Syncing..." : "Sync All Playlists Now"}</span>
          </button>
        </div>

        {syncStatus && (
          <div className="pt-2 border-t border-zinc-800/60 grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
            <div className="p-2 rounded-xl bg-zinc-900/60">
              <div className="text-[10px] text-zinc-400 uppercase font-semibold">Mapped Playlists</div>
              <div className="text-sm font-bold text-white mt-0.5">{syncStatus.mapped_playlists_count || 0}</div>
            </div>
            <div className="p-2 rounded-xl bg-zinc-900/60">
              <div className="text-[10px] text-zinc-400 uppercase font-semibold">Synced Playlists</div>
              <div className="text-sm font-bold text-emerald-400 mt-0.5">{syncStatus.synced_count || 0}</div>
            </div>
            <div className="p-2 rounded-xl bg-zinc-900/60">
              <div className="text-[10px] text-zinc-400 uppercase font-semibold">Pending Changes</div>
              <div className="text-sm font-bold text-amber-400 mt-0.5">{syncStatus.changes_detected_count || 0}</div>
            </div>
            <div className="p-2 rounded-xl bg-zinc-900/60">
              <div className="text-[10px] text-zinc-400 uppercase font-semibold">Last Auto-Sync</div>
              <div className="text-xs font-mono text-zinc-300 mt-0.5">
                {syncStatus.auto_sync?.last_run_at
                  ? new Date(syncStatus.auto_sync.last_run_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
                  : "Just now"}
              </div>
            </div>
          </div>
        )}

        {syncMsg && (
          <div className="text-[11px] font-mono text-amber-300 bg-amber-950/30 p-2 rounded-lg border border-amber-800/40">
            {syncMsg}
          </div>
        )}
      </div>

      {/* Input Console */}
      <div className="p-6 rounded-2xl glass-card space-y-4">
        <h3 className="text-sm font-bold text-white">Import YouTube Link</h3>
        <div className="space-y-3">
          <input
            type="text"
            placeholder="Paste YouTube Video URL or Playlist URL (e.g. https://www.youtube.com/watch?v=...)"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            className="w-full px-4 py-2.5 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-amber-500/50"
          />
          <input
            type="text"
            placeholder="Custom Target Playlist Name (Optional)"
            value={playlistName}
            onChange={(e) => setPlaylistName(e.target.value)}
            className="w-full px-4 py-2 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-amber-500/50"
          />
          <button
            onClick={handleStartImport}
            disabled={isImporting || !url.trim()}
            className="w-full py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-black font-bold text-xs flex items-center justify-center gap-2 shadow-lg transition-all cursor-pointer disabled:opacity-50"
          >
            {isImporting ? <RefreshCw size={16} className="animate-spin" /> : <Download size={16} />}
            <span>{isImporting ? "Importing Music Pipeline..." : "Start Ingestion Pipeline"}</span>
          </button>
        </div>
      </div>

      {/* Progress & Log Feed */}
      {(isImporting || logs.length > 0) && (
        <div className="p-6 rounded-2xl glass-card space-y-4 animate-in fade-in">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-white">{stage}</span>
            <span className="text-xs font-mono text-amber-400">{progress}%</span>
          </div>

          <div className="w-full h-2 bg-zinc-900 rounded-full overflow-hidden border border-zinc-800">
            <div
              className="h-full bg-amber-500 transition-all duration-300"
              style={{ width: `${progress}%` }}
            />
          </div>

          {/* Terminal Logs Box */}
          <div className="p-4 rounded-xl bg-[#000000] border border-zinc-800 font-mono text-[11px] text-zinc-300 space-y-1 max-h-48 overflow-y-auto">
            <div className="flex items-center gap-2 text-zinc-500 pb-1 border-b border-zinc-800">
              <Terminal size={14} />
              <span>Pipeline Step Logs</span>
            </div>
            {logs.map((log, idx) => (
              <div key={idx} className="flex items-start gap-2">
                <span className="text-amber-500">❯</span>
                <span>{log}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

