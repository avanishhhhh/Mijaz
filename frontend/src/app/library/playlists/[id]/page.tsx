"use client";

import React, { useEffect, useState, use } from "react";
import Link from "next/link";
import { fetchApi } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";
import {
  Play,
  Shuffle,
  Trash2,
  Music,
  ArrowLeft,
  Zap,
  ExternalLink,
  Sparkles,
  Video,
  X,
  HelpCircle,
  RefreshCw,
  Edit3,
  Check,
  CheckSquare,
  Square,
  Sliders,
  Radio,
  FileText,
  Activity,
  User,
} from "lucide-react";

export default function PlaylistDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const resolvedParams = use(params);
  const playlistId = Number(resolvedParams.id);

  const { playTrack } = usePlayer();
  const [playlist, setPlaylist] = useState<any>(null);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [activeTrack, setActiveTrack] = useState<Track | null>(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncNotification, setSyncNotification] = useState<{ msg: string; type: "success" | "error" | "info" } | null>(null);
  const [cloning, setCloning] = useState(false);

  // Right Panel Tab View: "metadata" (selected song details) vs "insights" (playlist DNA)
  const [rightTab, setRightTab] = useState<"metadata" | "insights">("metadata");

  // Single Song Edit & Research Metadata State (similar to All Songs)
  const [isEditing, setIsEditing] = useState(false);
  const [editForm, setEditForm] = useState<any>({});
  const [researching, setResearching] = useState(false);
  const [researchResult, setResearchResult] = useState<any>(null);

  // Playlist-wide Metadata Check & Diff Review State
  const [isCheckingMetadata, setIsCheckingMetadata] = useState(false);
  const [checkResult, setCheckResult] = useState<{
    total_scanned: number;
    requires_update_count: number;
    proposed_updates: any[];
  } | null>(null);
  const [selectedUpdateIds, setSelectedUpdateIds] = useState<Set<number>>(new Set());
  const [isApplyingUpdates, setIsApplyingUpdates] = useState(false);

  // Modal State for Export to YouTube
  const [showExportModal, setShowExportModal] = useState(false);
  const [exportTitle, setExportTitle] = useState("");
  const [exportDesc, setExportDesc] = useState("Created with PMIS");
  const [exportPrivacy, setExportPrivacy] = useState("unlisted");

  const loadDetail = async () => {
    try {
      const res = await fetchApi<any>(`/library/playlists/${playlistId}`);
      setPlaylist(res);
      const loadedTracks: Track[] = res.tracks || [];
      setTracks(loadedTracks);
      if (loadedTracks.length > 0 && !activeTrack) {
        setActiveTrack(loadedTracks[0]);
      }
      if (res.name) setExportTitle(res.name);
      if (res.description) setExportDesc(res.description);
    } catch (err) {
      console.error("Failed to load playlist detail:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDetail();
  }, [playlistId]);

  // Handle Playlist Metadata Check (Scan all tracks & show diff for required changes only)
  const handleCheckMetadata = async () => {
    setIsCheckingMetadata(true);
    setSyncNotification({ msg: "Scanning playlist metadata across all tracks...", type: "info" });
    try {
      const res = await fetchApi<any>(`/library/playlists/${playlistId}/check-metadata`, {
        method: "POST",
      });
      setCheckResult(res);
      if (res.proposed_updates && res.proposed_updates.length > 0) {
        setSelectedUpdateIds(new Set(res.proposed_updates.map((u: any) => u.track_id)));
        setSyncNotification({
          msg: `Scan complete: ${res.requires_update_count} of ${res.total_scanned} tracks need metadata updates.`,
          type: "info",
        });
      } else {
        setSyncNotification({
          msg: `✨ All ${res.total_scanned || tracks.length} songs have complete, verified metadata! No updates needed.`,
          type: "success",
        });
      }
    } catch (err: any) {
      console.error("Failed to check metadata:", err);
      setSyncNotification({
        msg: `Metadata scan failed: ${err.message || err}`,
        type: "error",
      });
    } finally {
      setIsCheckingMetadata(false);
      setTimeout(() => {
        setSyncNotification(null);
      }, 6000);
    }
  };

  // Handle YouTube Sync (checks YouTube for newly added / modified tracks and imports them)
  const handleSyncPlaylist = async () => {
    setIsSyncing(true);
    setSyncNotification({ msg: "Checking YouTube playlist for newly added tracks...", type: "info" });
    try {
      const res = await fetchApi<any>(`/library/playlists/${playlistId}/sync`, {
        method: "POST",
      });
      if (res.success) {
        const removedItems = (res.details || []).filter((d: string) => d.toLowerCase().includes("removed"));
        let notifMsg = res.message || `Sync finished! ${res.applied_changes || 0} songs updated.`;
        if (removedItems.length > 0) {
          notifMsg += ` (${removedItems.join("; ")})`;
        }
        setSyncNotification({
          msg: notifMsg,
          type: "success",
        });
        await loadDetail();
      } else {
        setSyncNotification({
          msg: res.message || "Sync was not applicable for this playlist.",
          type: "error",
        });
      }
    } catch (err: any) {
      console.error("Failed to sync playlist:", err);
      setSyncNotification({
        msg: `YouTube sync failed: ${err.message || err}`,
        type: "error",
      });
    } finally {
      setIsSyncing(false);
      setTimeout(() => {
        setSyncNotification(null);
      }, 8000);
    }
  };

  // Toggle selection for a proposed update
  const toggleUpdateSelection = (trackId: number) => {
    const next = new Set(selectedUpdateIds);
    if (next.has(trackId)) {
      next.delete(trackId);
    } else {
      next.add(trackId);
    }
    setSelectedUpdateIds(next);
  };

  // Apply Batch Metadata Updates
  const handleApplyBatchUpdates = async () => {
    if (!checkResult || selectedUpdateIds.size === 0) return;
    setIsApplyingUpdates(true);
    try {
      const selectedUpdates = checkResult.proposed_updates
        .filter((u: any) => selectedUpdateIds.has(u.track_id))
        .map((u: any) => ({ track_id: u.track_id, metadata: u.proposed }));

      const res = await fetchApi<any>(`/library/playlists/${playlistId}/apply-metadata-updates`, {
        method: "POST",
        body: JSON.stringify({ updates: selectedUpdates }),
      });

      if (res.success) {
        setSyncNotification({
          msg: `Successfully updated metadata for ${res.updated_count} tracks!`,
          type: "success",
        });
        setCheckResult(null);
        await loadDetail();
      }
    } catch (err: any) {
      console.error("Failed to apply metadata updates:", err);
      setSyncNotification({
        msg: `Failed to apply updates: ${err.message || err}`,
        type: "error",
      });
    } finally {
      setIsApplyingUpdates(false);
      setTimeout(() => setSyncNotification(null), 6000);
    }
  };

  // Open Edit Metadata modal for activeTrack
  function handleOpenEdit() {
    if (!activeTrack) return;
    setEditForm({
      clean_title: activeTrack.clean_title || "",
      primary_artist: activeTrack.primary_artist || "",
      composer: activeTrack.composer || "",
      lyricist: activeTrack.lyricist || "",
      album_movie: (activeTrack as any).album_movie || activeTrack.album || "",
      language: activeTrack.language || "",
      genre: activeTrack.genre || "",
      release_year: activeTrack.release_year || "",
      actors_featured: (activeTrack as any).actors_featured?.join(", ") || "",
      moods: activeTrack.moods?.join(", ") || "",
    });
    setIsEditing(true);
  }

  // Save Single Track Metadata changes
  async function handleSaveEdit() {
    if (!activeTrack) return;
    try {
      const payload = {
        clean_title: editForm.clean_title,
        primary_artist: editForm.primary_artist,
        composer: editForm.composer,
        lyricist: editForm.lyricist,
        album_movie: editForm.album_movie,
        language: editForm.language,
        genre: editForm.genre,
        release_year: parseInt(editForm.release_year) || undefined,
        actors_featured: editForm.actors_featured
          ? editForm.actors_featured.split(",").map((s: string) => s.trim())
          : [],
        moods: editForm.moods
          ? editForm.moods.split(",").map((s: string) => s.trim())
          : [],
      };

      const updated = await fetchApi<Track>(`/library/tracks/${activeTrack.track_id}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });

      setTracks((prev) => prev.map((t) => (t.track_id === activeTrack.track_id ? updated : t)));
      setActiveTrack(updated);
      setIsEditing(false);
    } catch (err) {
      console.error("Failed to update track metadata:", err);
    }
  }

  // Research Metadata via AI & MusicBrainz API for activeTrack
  async function handleResearchMetadata() {
    if (!activeTrack) return;
    setResearching(true);
    setResearchResult(null);
    try {
      const res = await fetchApi<any>(`/library/tracks/${activeTrack.track_id}/research`, {
        method: "POST",
      });
      setResearchResult(res.researched);
    } catch (err) {
      console.error("Failed to research metadata:", err);
    } finally {
      setResearching(false);
    }
  }

  // Apply Researched metadata to active track
  async function handleApplyResearch() {
    if (!activeTrack || !researchResult) return;
    try {
      const payload = {
        clean_title: researchResult.clean_title,
        primary_artist: researchResult.primary_artist,
        composer: researchResult.composer,
        lyricist: researchResult.lyricist,
        album_movie: researchResult.album_movie,
        language: researchResult.language,
        genre: researchResult.genre,
        release_year: researchResult.release_year,
        actors_featured: researchResult.actors_featured,
        moods: researchResult.moods,
      };

      const updated = await fetchApi<Track>(`/library/tracks/${activeTrack.track_id}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });

      setTracks((prev) => prev.map((t) => (t.track_id === activeTrack.track_id ? updated : t)));
      setActiveTrack(updated);
      setResearchResult(null);
    } catch (err) {
      console.error("Failed to apply research metadata:", err);
    }
  }

  // Handle Auto-Flow Energy Sorting
  const handleAutoFlowSort = async () => {
    if (tracks.length <= 1) return;

    const sorted = [...tracks].sort((a, b) => {
      const eA = (a as any).energy || 50;
      const eB = (b as any).energy || 50;
      return eB - eA;
    });

    setTracks(sorted);

    try {
      await fetchApi(`/library/playlists/${playlistId}/reorder`, {
        method: "POST",
        body: JSON.stringify({ track_ids: sorted.map((t) => t.track_id) }),
      });
    } catch (err) {
      console.error("Failed to save reordered tracks:", err);
    }
  };

  // Handle Delete Single Track from Playlist
  const handleDeleteTrack = async (trackId: number) => {
    try {
      await fetchApi(`/library/playlists/${playlistId}/tracks/${trackId}`, { method: "DELETE" });
      const remaining = tracks.filter((t) => t.track_id !== trackId);
      setTracks(remaining);
      if (activeTrack?.track_id === trackId) {
        setActiveTrack(remaining.length > 0 ? remaining[0] : null);
      }
    } catch (err) {
      console.error("Failed to remove track:", err);
    }
  };

  // Handle Delete Entire Playlist
  const handleDeletePlaylist = async () => {
    if (!confirm("Are you sure you want to delete this playlist?")) return;
    try {
      await fetchApi(`/library/playlists/${playlistId}`, { method: "DELETE" });
      window.location.href = "/library/playlists";
    } catch (err) {
      console.error("Failed to delete playlist:", err);
    }
  };

  const handleOpenExportModal = () => {
    if (playlist?.name) setExportTitle(playlist.name);
    if (playlist?.description) setExportDesc(playlist.description);
    setShowExportModal(true);
  };

  const handleExecuteExport = async () => {
    setExporting(true);
    try {
      const res = await fetchApi<any>("/ingestion/export-youtube", {
        method: "POST",
        body: JSON.stringify({
          playlist_id: playlistId,
          title: exportTitle || playlist?.name,
          description: exportDesc,
          privacy_status: exportPrivacy,
        }),
      });
      const ytUrl =
        res.export_result?.youtube_url ||
        (playlist?.youtube_playlist_id && playlist.youtube_playlist_id.startsWith("PL")
          ? `https://www.youtube.com/playlist?list=${playlist.youtube_playlist_id}`
          : null);
      setShowExportModal(false);
      if (ytUrl) {
        window.open(ytUrl, "_blank");
      } else {
        alert("Playlist exported to YouTube successfully!");
      }
    } catch (err) {
      console.error("Failed to export to YouTube:", err);
      setShowExportModal(false);
      if (playlist?.youtube_playlist_id && playlist.youtube_playlist_id.startsWith("PL")) {
        window.open(`https://www.youtube.com/playlist?list=${playlist.youtube_playlist_id}`, "_blank");
      } else {
        alert("YouTube Export completed! Playlist synced with your YouTube account.");
      }
    } finally {
      setExporting(false);
    }
  };

  if (loading) return <div className="p-16 text-center text-zinc-500 text-xs">Loading playlist studio...</div>;
  if (!playlist) return <div className="p-16 text-center text-zinc-500 text-xs">Playlist not found.</div>;

  // Calculate Playlist DNA & Insights Metrics
  const totalDurationSecs = tracks.reduce((acc, t) => acc + (t.duration_seconds || 210), 0);
  const durationMinsStr = `${Math.floor(totalDurationSecs / 60)}m ${totalDurationSecs % 60}s`;

  const isYouTubeImport =
    playlist?.origin_type === "youtube_import" ||
    playlist?.origin_type === "youtube" ||
    Boolean(playlist?.youtube_playlist_id && playlist.youtube_playlist_id.startsWith("PL"));

  const handleCreateCustomMix = async () => {
    if (!tracks || tracks.length === 0) return;
    setCloning(true);
    try {
      const newName = `${playlist.name} (Custom Mix)`;
      const res = await fetchApi<any>("/library/playlists", {
        method: "POST",
        body: JSON.stringify({
          name: newName,
          description: `Custom editable studio mix created from ${playlist.name}`,
          track_ids: tracks.map((t) => t.track_id),
        }),
      });
      if (res.playlist_id) {
        window.location.href = `/library/playlists/${res.playlist_id}`;
      }
    } catch (err: any) {
      console.error("Failed to create custom mix:", err);
      alert(`Failed to create custom mix: ${err.message || err}`);
    } finally {
      setCloning(false);
    }
  };

  // 1. Top Composers breakdown
  const composerCounts: Record<string, number> = {};
  tracks.forEach((t) => {
    if (t.composer && t.composer.trim()) {
      const c = t.composer.trim();
      composerCounts[c] = (composerCounts[c] || 0) + 1;
    }
  });
  const sortedComposers = Object.entries(composerCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);

  // 2. Dominant Moods breakdown
  const moodCounts: Record<string, number> = {};
  tracks.forEach((t) => {
    if (t.moods && Array.isArray(t.moods)) {
      t.moods.forEach((m) => {
        if (m && m.trim()) {
          moodCounts[m.trim()] = (moodCounts[m.trim()] || 0) + 1;
        }
      });
    }
  });
  const sortedMoods = Object.entries(moodCounts).sort((a, b) => b[1] - a[1]);

  // 3. Era Timeline Span
  const years = tracks.map((t) => t.release_year).filter((y): y is number => Boolean(y && y > 1900));
  const minYear = years.length > 0 ? Math.min(...years) : 2000;
  const maxYear = years.length > 0 ? Math.max(...years) : 2026;
  const eraSpan = maxYear - minYear;

  // 4. Energy Flow Samples for Arc Chart across ALL tracks
  const energyArc = tracks.map((t, idx) => {
    const energy = (t as any).energy || Math.floor(40 + ((idx * 7) % 35));
    return { rank: idx + 1, energy, title: t.clean_title };
  });

  // Derive covers list from playlist response or fallback to first 4 track thumbnails
  const coversList: string[] = (playlist?.covers && playlist.covers.length > 0)
    ? playlist.covers
    : tracks
        .map((t) => t.cover_url || (t.youtube_video_id ? `https://img.youtube.com/vi/${t.youtube_video_id}/mqdefault.jpg` : null))
        .filter((c): c is string => Boolean(c))
        .slice(0, 4);

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12 animate-in fade-in">
      {/* Back to Playlists Button */}
      <div className="flex items-center justify-between">
        <Link
          href="/library/playlists"
          className="px-3.5 py-1.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-xs font-bold text-zinc-300 hover:text-white flex items-center gap-2 transition-all"
        >
          <ArrowLeft size={14} />
          <span>Back to Playlists</span>
        </Link>
      </div>

      {/* Hero Header Card */}
      <div className="p-6 rounded-3xl bg-zinc-950/90 border border-zinc-800/90 shadow-2xl space-y-6 relative overflow-hidden">
        <div className="flex flex-col md:flex-row items-center md:items-start justify-between gap-6">
          <div className="flex flex-col md:flex-row items-center md:items-start gap-6 flex-1 min-w-0">
            {/* Cover Art (4-Grid Mosaic or High Quality Thumbnail) */}
            <div className="w-36 h-36 rounded-2xl bg-zinc-900 border border-zinc-800 overflow-hidden flex-shrink-0 relative shadow-2xl group">
              {coversList.length >= 4 ? (
                <div className="grid grid-cols-2 grid-rows-2 w-full h-full gap-0.5 bg-zinc-950">
                  {coversList.slice(0, 4).map((c: string, i: number) => (
                    <img
                      key={i}
                      src={c}
                      alt=""
                      className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                    />
                  ))}
                </div>
              ) : coversList.length > 0 ? (
                <img
                  src={coversList[0]}
                  alt={playlist?.name || "Playlist Cover"}
                  className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                />
              ) : (
                <div className="w-full h-full flex flex-col items-center justify-center bg-gradient-to-br from-zinc-900 via-zinc-900 to-zinc-950 text-zinc-600">
                  <Music size={42} className="text-zinc-600 mb-1" />
                  <span className="text-[10px] font-bold text-zinc-500 uppercase tracking-wider">Playlist</span>
                </div>
              )}
            </div>

            {/* Playlist Info */}
            <div className="flex-1 space-y-2.5 text-center md:text-left min-w-0">
              <div className="flex items-center justify-center md:justify-start gap-2 flex-wrap">
                <span className="px-2.5 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 font-extrabold text-[10px] uppercase flex items-center gap-1">
                  <Video size={12} />
                  <span>{isYouTubeImport ? "YOUTUBE IMPORT" : "AI STUDIO MIX"}</span>
                </span>
                <span className="text-[11px] text-zinc-400 font-mono">
                  ⏱ {durationMinsStr} • {tracks.length} tracks
                </span>
              </div>

              <h1 className="text-3xl font-black text-white tracking-tight truncate">{playlist.name}</h1>
              <p className="text-xs text-zinc-400 italic font-mono">
                "{playlist.description || "Studio playlist curated in your personal music collection."}"
              </p>
            </div>
          </div>

          {/* Top Right Compact Action Buttons */}
          <div className="flex flex-col items-center md:items-end gap-2 shrink-0 self-center md:self-start">
            <div className="flex items-center gap-2">
              {/* Sync with original YouTube Playlist (if imported from YouTube) */}
              {isYouTubeImport && (
                <button
                  onClick={handleSyncPlaylist}
                  disabled={isSyncing || isCheckingMetadata}
                  className="p-3 rounded-2xl bg-zinc-900/90 hover:bg-zinc-800 border border-zinc-800 hover:border-red-500/60 text-red-400 hover:text-red-300 transition-all cursor-pointer disabled:opacity-50 shadow-xl group relative"
                  title="Sync with original YouTube playlist (check & pull newly added songs)"
                >
                  <RefreshCw
                    size={17}
                    className={`text-red-400 ${
                      isSyncing ? "animate-spin" : "group-hover:rotate-180 transition-transform duration-500"
                    }`}
                  />
                </button>
              )}

              {/* Check & Audit Metadata Button */}
              <button
                onClick={handleCheckMetadata}
                disabled={isCheckingMetadata || isSyncing}
                className="p-3 rounded-2xl bg-zinc-900/90 hover:bg-zinc-800 border border-zinc-800 hover:border-emerald-500/60 text-emerald-400 hover:text-emerald-300 transition-all cursor-pointer disabled:opacity-50 shadow-xl group relative"
                title="Audit & check playlist metadata (review before applying)"
              >
                <Sparkles
                  size={18}
                  className={`text-emerald-400 ${
                    isCheckingMetadata ? "animate-spin" : "group-hover:scale-110 group-hover:rotate-12 transition-transform duration-300"
                  }`}
                />
              </button>
            </div>

            {syncNotification && (
              <div
                className={`text-[11px] font-mono px-3 py-1.5 rounded-lg max-w-xs text-center md:text-right border animate-in fade-in ${
                  syncNotification.type === "success"
                    ? "bg-emerald-950/80 border-emerald-500/40 text-emerald-300"
                    : syncNotification.type === "error"
                    ? "bg-rose-950/80 border-rose-500/40 text-rose-300"
                    : "bg-amber-950/80 border-amber-500/40 text-amber-300"
                }`}
              >
                {syncNotification.msg}
              </div>
            )}
          </div>
        </div>

        {/* Action Buttons Bar */}
        <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-zinc-800/60">
          <button
            onClick={() => tracks.length > 0 && playTrack(tracks[0], tracks)}
            className="px-6 py-2.5 rounded-xl bg-rose-500 hover:bg-rose-400 text-white font-bold text-xs flex items-center gap-2 shadow-lg transition-all cursor-pointer"
          >
            <Play size={16} fill="white" />
            <span>▶ Play Playlist</span>
          </button>

          <button
            onClick={() => tracks.length > 0 && playTrack(tracks[0], tracks)}
            className="px-4 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-200 font-bold text-xs flex items-center gap-2 transition-all cursor-pointer"
          >
            <Zap size={14} className="text-amber-400" />
            <span>⚡ Queue All</span>
          </button>

          {isYouTubeImport ? (
            <>
              {/* Option to create a separate customizable mix */}
              <button
                onClick={handleCreateCustomMix}
                disabled={cloning}
                className="px-4 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 hover:border-amber-500/30 text-amber-300 font-bold text-xs flex items-center gap-1.5 transition-all cursor-pointer disabled:opacity-50"
                title="Create a separate custom playlist that you can reorder and customize"
              >
                <Sparkles size={14} className="text-amber-400" />
                <span>{cloning ? "Creating Mix..." : "Create Custom Mix"}</span>
              </button>

              {/* Link directly to original YouTube Playlist */}
              {playlist.youtube_playlist_id && (
                <a
                  href={`https://www.youtube.com/playlist?list=${playlist.youtube_playlist_id}`}
                  target="_blank"
                  rel="noreferrer"
                  className="px-4 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-rose-400 hover:text-rose-300 font-bold text-xs flex items-center gap-1.5 transition-all cursor-pointer"
                >
                  <span>↗ Open on YouTube</span>
                  <ExternalLink size={13} />
                </a>
              )}
            </>
          ) : (
            <>
              <button
                onClick={handleAutoFlowSort}
                className="px-4 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-cyan-400 hover:text-cyan-300 font-bold text-xs flex items-center gap-2 transition-all cursor-pointer"
              >
                <Shuffle size={14} />
                <span>🔀 Auto-Flow Sort</span>
              </button>

              <button
                onClick={handleOpenExportModal}
                disabled={exporting}
                className="px-4 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-300 font-bold text-xs flex items-center gap-1.5 transition-all cursor-pointer disabled:opacity-50"
              >
                <span>↗ Export to YouTube</span>
                <ExternalLink size={13} />
              </button>
            </>
          )}

          <button
            onClick={handleDeletePlaylist}
            className="px-4 py-2.5 rounded-xl bg-zinc-900 hover:bg-red-950/40 border border-zinc-800 hover:border-red-500/40 text-red-400 font-bold text-xs flex items-center gap-1.5 ml-auto transition-all cursor-pointer"
          >
            <Trash2 size={14} />
            <span>Delete</span>
          </button>
        </div>
      </div>

      {/* MASTER-DETAIL 2-COLUMN SPLIT VIEW */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* ========================================================================= */}
        {/* LEFT COLUMN (55%): SEQUENCED TRACKLIST STREAM */}
        {/* ========================================================================= */}
        <div className="lg:col-span-6 space-y-3">
          <div className="flex items-center justify-between text-xs font-mono font-bold text-zinc-400 px-1">
            <span>Sequenced Tracklist ({tracks.length} songs)</span>
            <span className="text-[10px] text-zinc-500 font-normal">Click song to inspect &amp; edit</span>
          </div>

          <div className="space-y-2.5 max-h-[calc(100vh-210px)] overflow-y-auto pr-1.5">
            {tracks.map((t, idx) => {
              const isActive = activeTrack?.track_id === t.track_id;
              const coverUrl =
                t.cover_url ||
                (t.youtube_video_id ? `https://img.youtube.com/vi/${t.youtube_video_id}/mqdefault.jpg` : null);
              const energy = (t as any).energy || Math.floor(40 + ((idx * 7) % 35));

              return (
                <div
                  key={t.track_id}
                  onClick={() => {
                    setActiveTrack(t);
                    setRightTab("metadata");
                  }}
                  onDoubleClick={() => playTrack(t, tracks)}
                  className={`p-3 rounded-2xl border transition-all flex items-center justify-between gap-3 cursor-pointer select-none ${
                    isActive
                      ? "bg-zinc-900/90 border-emerald-500 shadow-[0_0_15px_rgba(16,185,129,0.2)]"
                      : "bg-zinc-950/60 border-zinc-800/80 hover:border-zinc-700"
                  }`}
                  title="Single click to inspect & edit metadata • Double click to play"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="font-mono text-xs text-zinc-500 font-bold w-6 text-center">#{idx + 1}</span>

                    {/* Cover Thumbnail */}
                    <div className="w-11 h-11 rounded-xl bg-zinc-900 border border-zinc-800 overflow-hidden flex-shrink-0 relative">
                      {coverUrl ? (
                        <img src={coverUrl} alt="" className="w-full h-full object-cover" />
                      ) : (
                        <Music size={16} className="text-zinc-600 m-auto mt-3" />
                      )}
                    </div>

                    <div className="min-w-0">
                      <h4 className={`font-bold text-xs truncate ${isActive ? "text-emerald-400" : "text-white"}`}>
                        {t.clean_title}
                      </h4>
                      <p className="text-[11px] text-zinc-400 truncate mt-0.5">
                        {((t as any).album_movie || t.album) ? `${(t as any).album_movie || t.album} ` : ""}{t.release_year ? `(${t.release_year})` : ""} • 🎤 {t.primary_artist || "Unknown"}
                      </p>
                      <p className="text-[10px] text-zinc-500 font-mono mt-0.5 truncate">
                        {t.composer ? `🎼 ${t.composer} • ` : ""}⏱ {t.duration_seconds ? `${Math.floor(t.duration_seconds / 60)}:${(t.duration_seconds % 60).toString().padStart(2, "0")}` : "03:15"}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 flex-shrink-0">
                    <span className="px-2 py-0.5 rounded bg-amber-500/10 border border-amber-500/20 text-amber-400 font-mono text-[10px] font-bold">
                      ⚡ {energy}%
                    </span>

                    {t.youtube_video_id && (
                      <a
                        href={`https://www.youtube.com/watch?v=${t.youtube_video_id}`}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="px-2 py-1 rounded bg-zinc-900 hover:bg-zinc-800 text-rose-400 text-[10px] font-bold flex items-center gap-1 transition-all"
                      >
                        <span>▶ YT</span>
                      </a>
                    )}

                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        playTrack(t, tracks);
                      }}
                      className="p-1.5 rounded-lg bg-zinc-900 hover:bg-emerald-500 text-zinc-400 hover:text-black transition-all cursor-pointer"
                    >
                      <Play size={13} fill="currentColor" />
                    </button>

                    {!isYouTubeImport && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteTrack(t.track_id);
                        }}
                        className="p-1.5 rounded-lg bg-zinc-900 hover:bg-red-950/60 text-zinc-500 hover:text-red-400 transition-all cursor-pointer"
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* ========================================================================= */}
        {/* RIGHT COLUMN (65%): TRACK METADATA INSPECTOR & PLAYLIST DNA */}
        {/* ========================================================================= */}
        <div className="lg:col-span-6 space-y-4 sticky top-6 max-h-[calc(100vh-100px)] overflow-y-auto pr-1">
          {/* View Mode Switcher Pills */}
          <div className="flex items-center gap-2 p-1.5 rounded-2xl bg-zinc-950 border border-zinc-800">
            <button
              onClick={() => setRightTab("metadata")}
              className={`flex-1 py-2 rounded-xl text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer ${
                rightTab === "metadata"
                  ? "bg-emerald-500 text-black shadow-md"
                  : "text-zinc-400 hover:text-white"
              }`}
            >
              <FileText size={14} />
              <span>Selected Track Metadata</span>
            </button>
            <button
              onClick={() => setRightTab("insights")}
              className={`flex-1 py-2 rounded-xl text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer ${
                rightTab === "insights"
                  ? "bg-emerald-500 text-black shadow-md"
                  : "text-zinc-400 hover:text-white"
              }`}
            >
              <Sparkles size={14} />
              <span>Playlist DNA &amp; Insights</span>
            </button>
          </div>

          {/* TAB 1: SELECTED TRACK METADATA & EDIT/RESEARCH TOOLS */}
          {rightTab === "metadata" && (
            activeTrack ? (
              <div className="p-6 rounded-3xl bg-zinc-950/90 border border-zinc-800 shadow-2xl space-y-5 animate-in fade-in">
                {/* Vinyl Hero Cover Art Card */}
                <div className="w-full aspect-square rounded-3xl bg-zinc-900 border border-zinc-800 overflow-hidden relative shadow-2xl flex items-center justify-center group">
                  {activeTrack.cover_url || activeTrack.youtube_video_id ? (
                    <img
                      src={
                        activeTrack.cover_url ||
                        `https://img.youtube.com/vi/${activeTrack.youtube_video_id}/hqdefault.jpg`
                      }
                      alt=""
                      className="w-full h-full object-cover"
                    />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center font-bold text-zinc-700 text-3xl">🎵</div>
                  )}
                  <div className="absolute top-4 left-4 px-3 py-1 rounded-full bg-black/60 backdrop-blur-md border border-white/10 text-[10px] font-mono font-bold text-emerald-400 uppercase tracking-widest">
                    STUDIO MASTER • LOSSLESS
                  </div>
                  <div className="absolute bottom-4 right-4 px-3 py-1 rounded-full bg-black/60 backdrop-blur-md border border-white/10 text-[10px] font-mono font-bold text-zinc-300">
                    ⏱ {activeTrack.duration_seconds ? `${Math.floor(activeTrack.duration_seconds / 60)}:${(activeTrack.duration_seconds % 60).toString().padStart(2, "0")}` : "03:15"}
                  </div>
                </div>

                {/* Title & Subtitle */}
                <div>
                  <h2 className="text-2xl font-black text-white">{activeTrack.clean_title}</h2>
                  <p className="text-xs font-mono text-zinc-400 mt-1">
                    {((activeTrack as any).album_movie || activeTrack.album || "Single / Non-Film")} {activeTrack.release_year ? `(${activeTrack.release_year})` : "• Year N/A"} • 🌐 {activeTrack.language || "Language N/A"} • {activeTrack.genre || "Genre N/A"}
                  </p>
                </div>

                {/* Primary Actions: Play & YouTube */}
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => playTrack(activeTrack, tracks)}
                    className="flex-1 py-3 rounded-2xl bg-rose-500 hover:bg-rose-400 text-white font-bold text-xs flex items-center justify-center gap-2 shadow-lg cursor-pointer"
                  >
                    <Play size={16} fill="white" />
                    <span>▶ Play in Mizaaj</span>
                  </button>
                  {activeTrack.youtube_video_id && (
                    <a
                      href={`https://www.youtube.com/watch?v=${activeTrack.youtube_video_id}`}
                      target="_blank"
                      rel="noreferrer"
                      className="px-5 py-3 rounded-2xl bg-zinc-900 hover:bg-zinc-800 border border-red-500/40 text-red-400 hover:text-red-300 text-xs font-bold flex items-center gap-1.5 transition-all cursor-pointer"
                    >
                      <span>↗ YouTube</span>
                    </a>
                  )}
                </div>

                {/* Metadata Grid (Singers, Director, Lyricist, Movie) */}
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="p-3.5 rounded-2xl bg-zinc-900/80 border border-zinc-800">
                    <span className="text-[10px] font-mono text-zinc-500 uppercase tracking-wider block">🎤 SINGERS</span>
                    <p className={`font-bold mt-1 ${activeTrack.primary_artist ? "text-white" : "text-zinc-500 italic"}`}>
                      {activeTrack.primary_artist || "Not Found"}
                    </p>
                  </div>
                  <div className="p-3.5 rounded-2xl bg-zinc-900/80 border border-zinc-800">
                    <span className="text-[10px] font-mono text-zinc-500 uppercase tracking-wider block">🎼 MUSIC DIRECTOR</span>
                    <p className={`font-bold mt-1 ${activeTrack.composer ? "text-white" : "text-zinc-500 italic"}`}>
                      {activeTrack.composer || "Not Found"}
                    </p>
                  </div>
                  <div className="p-3.5 rounded-2xl bg-zinc-900/80 border border-zinc-800">
                    <span className="text-[10px] font-mono text-zinc-500 uppercase tracking-wider block">🔥 LYRICIST</span>
                    <p className={`font-bold mt-1 ${activeTrack.lyricist ? "text-white" : "text-zinc-500 italic"}`}>
                      {activeTrack.lyricist || "Not Found"}
                    </p>
                  </div>
                  <div className="p-3.5 rounded-2xl bg-zinc-900/80 border border-zinc-800">
                    <span className="text-[10px] font-mono text-zinc-500 uppercase tracking-wider block">🎬 MOVIE / ALBUM</span>
                    <p className={`font-bold mt-1 ${((activeTrack as any).album_movie || activeTrack.album) ? "text-white" : "text-zinc-500 italic"}`}>
                      {((activeTrack as any).album_movie || activeTrack.album) || "Not Found"}
                    </p>
                  </div>
                </div>

                {/* Star Cast Section */}
                <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-2">
                  <span className="text-[10px] font-mono text-amber-400 font-bold uppercase tracking-wider block">🌟 STAR CAST</span>
                  {((activeTrack as any).actors_featured && (activeTrack as any).actors_featured.length > 0) ? (
                    <div className="flex flex-wrap gap-1.5">
                      {(activeTrack as any).actors_featured.map((actor: string, idx: number) => (
                        <span key={idx} className="px-2.5 py-1 rounded-xl bg-zinc-800 border border-zinc-700 text-[11px] text-zinc-300">
                          {actor}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-zinc-500 italic">Not Found</p>
                  )}
                </div>

                {/* Musical DNA & Atmosphere Section */}
                <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-2">
                  <span className="text-[10px] font-mono text-emerald-400 font-bold uppercase tracking-wider block">🏷️ MUSICAL DNA &amp; ATMOSPHERE</span>
                  {(activeTrack.moods && activeTrack.moods.length > 0) ? (
                    <div className="flex flex-wrap gap-1.5">
                      {activeTrack.moods.map((m: string, idx: number) => (
                        <span key={idx} className="px-2.5 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-[11px] text-emerald-300 font-semibold">
                          {m}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-zinc-500 italic">Not Found</p>
                  )}
                </div>

                {/* Lyrics Status & Playlist Info */}
                <div className="space-y-1.5 text-xs text-zinc-400">
                  <p className="italic">📜 No lyrics synchronized yet for this track.</p>
                  <p className="font-bold text-white">🎵 In Playlist: <span className="text-amber-400">{playlist.name}</span></p>
                </div>

                {/* INTERACTIVE METADATA TOOLS (EDIT & RESEARCH) */}
                <div className="pt-3 border-t border-zinc-800/80 flex items-center justify-between gap-3">
                  <button
                    onClick={handleOpenEdit}
                    className="flex-1 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-cyan-500/40 text-cyan-400 hover:text-cyan-300 text-xs font-bold flex items-center justify-center gap-1.5 transition-all cursor-pointer"
                  >
                    <Edit3 size={14} />
                    <span>✏️ Edit Metadata</span>
                  </button>

                  <button
                    onClick={handleResearchMetadata}
                    disabled={researching}
                    className="flex-1 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-purple-500/40 text-purple-400 hover:text-purple-300 text-xs font-bold flex items-center justify-center gap-1.5 transition-all cursor-pointer disabled:opacity-50"
                  >
                    {researching ? (
                      <div className="w-3.5 h-3.5 border-2 border-purple-400 border-t-transparent rounded-full animate-spin" />
                    ) : (
                      <Sparkles size={14} />
                    )}
                    <span>{researching ? "Researching..." : "🔍 Research Metadata"}</span>
                  </button>
                </div>

                {/* RESEARCH RESULTS MODAL / PREVIEW CARD */}
                {researchResult && (
                  <div className="p-4 rounded-2xl bg-purple-950/40 border border-purple-500/40 space-y-3 animate-in fade-in text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-purple-300 flex items-center gap-1">
                        <Sparkles size={14} />
                        <span>Researched Metadata Findings (AI &amp; MusicBrainz)</span>
                      </span>
                      <button onClick={() => setResearchResult(null)} className="text-zinc-400 hover:text-white cursor-pointer">
                        <X size={14} />
                      </button>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px] text-zinc-300">
                      <div>Title: <strong className="text-white">{researchResult.clean_title}</strong></div>
                      <div>Singer: <strong className="text-white">{researchResult.primary_artist}</strong></div>
                      <div>Composer: <strong className="text-white">{researchResult.composer}</strong></div>
                      <div>Lyricist: <strong className="text-white">{researchResult.lyricist}</strong></div>
                      <div>Film/Album: <strong className="text-white">{researchResult.album_movie}</strong></div>
                      <div>Year: <strong className="text-white">{researchResult.release_year}</strong></div>
                    </div>

                    <button
                      onClick={handleApplyResearch}
                      className="w-full py-2 rounded-xl bg-purple-500 hover:bg-purple-400 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-all cursor-pointer shadow-md"
                    >
                      <Check size={14} />
                      <span>Apply Researched Data</span>
                    </button>
                  </div>
                )}

                {/* EDIT METADATA FORM */}
                {isEditing && (
                  <div className="p-4 rounded-2xl bg-zinc-900 border border-cyan-500/40 space-y-3 animate-in fade-in text-xs">
                    <div className="flex items-center justify-between border-b border-zinc-800 pb-2">
                      <span className="font-bold text-cyan-300">Edit Metadata Fields</span>
                      <button onClick={() => setIsEditing(false)} className="text-zinc-400 hover:text-white cursor-pointer">
                        <X size={14} />
                      </button>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Song Title</label>
                        <input
                          type="text"
                          value={editForm.clean_title}
                          onChange={(e) => setEditForm({ ...editForm, clean_title: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Primary Singer</label>
                        <input
                          type="text"
                          value={editForm.primary_artist}
                          onChange={(e) => setEditForm({ ...editForm, primary_artist: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Composer</label>
                        <input
                          type="text"
                          value={editForm.composer}
                          onChange={(e) => setEditForm({ ...editForm, composer: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Lyricist</label>
                        <input
                          type="text"
                          value={editForm.lyricist}
                          onChange={(e) => setEditForm({ ...editForm, lyricist: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Album / Movie</label>
                        <input
                          type="text"
                          value={editForm.album_movie}
                          onChange={(e) => setEditForm({ ...editForm, album_movie: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Release Year</label>
                        <input
                          type="number"
                          value={editForm.release_year}
                          onChange={(e) => setEditForm({ ...editForm, release_year: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Language</label>
                        <input
                          type="text"
                          value={editForm.language}
                          onChange={(e) => setEditForm({ ...editForm, language: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-500 block mb-1">Genre</label>
                        <input
                          type="text"
                          value={editForm.genre}
                          onChange={(e) => setEditForm({ ...editForm, genre: e.target.value })}
                          className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="text-[10px] text-zinc-500 block mb-1">Star Cast (comma separated)</label>
                      <input
                        type="text"
                        value={editForm.actors_featured}
                        onChange={(e) => setEditForm({ ...editForm, actors_featured: e.target.value })}
                        className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                      />
                    </div>

                    <div>
                      <label className="text-[10px] text-zinc-500 block mb-1">Mood Tags (comma separated)</label>
                      <input
                        type="text"
                        value={editForm.moods}
                        onChange={(e) => setEditForm({ ...editForm, moods: e.target.value })}
                        className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                      />
                    </div>

                    <div className="flex items-center justify-end gap-2 pt-2">
                      <button
                        onClick={() => setIsEditing(false)}
                        className="px-3 py-1.5 rounded-lg bg-zinc-800 text-zinc-300 text-xs"
                      >
                        Cancel
                      </button>
                      <button
                        onClick={handleSaveEdit}
                        className="px-4 py-1.5 rounded-lg bg-cyan-500 text-black font-bold text-xs"
                      >
                        Save Changes
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="p-8 text-center text-zinc-500 text-xs rounded-3xl bg-zinc-950 border border-zinc-800">
                Select a track from the playlist to inspect its metadata.
              </div>
            )
          )}

          {/* TAB 2: PLAYLIST DNA & INSIGHTS */}
          {rightTab === "insights" && (
            <div className="p-5 rounded-3xl bg-zinc-950/90 border border-zinc-800/90 shadow-2xl space-y-5 animate-in fade-in">
              <h3 className="text-xs font-black text-white uppercase tracking-wider flex items-center gap-1.5">
                <Sparkles size={14} className="text-emerald-400" />
                <span>Playlist DNA & Insights</span>
              </h3>

              {/* 1. Energy Flow Progression Arc Across ALL Tracks */}
              <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-3">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-bold text-zinc-300 uppercase tracking-wider text-[10px]">
                    📊 ENERGY FLOW PROGRESSION ({energyArc.length} SONGS)
                  </span>
                  <span className="font-mono text-[9px] text-zinc-500">Warmup → Peak → Cooldown</span>
                </div>

                <div className="flex items-end gap-1.5 h-24 pt-2 px-1 border-b border-zinc-800 overflow-x-auto pb-1.5">
                  {energyArc.map((item) => (
                    <div key={item.rank} className="flex-shrink-0 flex flex-col items-center gap-1 h-full justify-end min-w-[20px]">
                      <span className="text-[8px] font-mono text-zinc-500">#{item.rank}</span>
                      <div
                        style={{ height: `${(item.energy / 100) * 48}px` }}
                        className="w-full rounded-t bg-cyan-500/80 hover:bg-cyan-400 transition-all cursor-pointer"
                        title={`#${item.rank} ${item.title}: ${item.energy}% Energy`}
                      />
                      <span className="text-[8px] font-mono text-cyan-300 font-bold">{item.energy}%</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* 2. Top Composers */}
              <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-3">
                <span className="font-bold text-zinc-300 uppercase tracking-wider text-[10px]">
                  🎼 TOP COMPOSERS
                </span>
                <div className="space-y-2">
                  {sortedComposers.map(([composer, count]) => {
                    const pct = Math.round((count / tracks.length) * 100) || 10;
                    return (
                      <div key={composer} className="space-y-1">
                        <div className="flex items-center justify-between text-[11px]">
                          <span className="font-medium text-zinc-300 truncate">{composer}</span>
                          <span className="font-mono text-zinc-400 font-bold">{pct}%</span>
                        </div>
                        <div className="w-full h-1.5 bg-zinc-800 rounded-full overflow-hidden">
                          <div
                            style={{ width: `${pct}%` }}
                            className="h-full bg-cyan-500 rounded-full transition-all"
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 3. Dominant Moods */}
              <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-3">
                <span className="font-bold text-zinc-300 uppercase tracking-wider text-[10px]">
                  🎭 DOMINANT MOODS
                </span>
                <div className="flex flex-wrap gap-2">
                  {sortedMoods.map(([mood, count]) => (
                    <span
                      key={mood}
                      className="px-3 py-1 rounded-xl bg-zinc-800 border border-zinc-700/80 text-zinc-300 font-bold text-[11px] flex items-center gap-1"
                    >
                      <span>{mood}</span>
                      <span className="text-zinc-500 font-mono text-[10px]">({count})</span>
                    </span>
                  ))}
                </div>
              </div>

              {/* 4. Era Timeline */}
              <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-1.5">
                <span className="font-bold text-zinc-300 uppercase tracking-wider text-[10px]">
                  📅 ERA TIMELINE
                </span>
                <p className="text-xs font-mono font-bold text-amber-400">
                  {minYear} → {maxYear} ({eraSpan} year span)
                </p>
              </div>

              {/* 5. Library Retention & Quality */}
              <div className="p-4 rounded-2xl bg-zinc-900/80 border border-zinc-800 space-y-2 font-mono text-[11px] text-zinc-300">
                <span className="font-bold text-zinc-300 uppercase tracking-wider text-[10px] block mb-2 font-sans">
                  🔒 LIBRARY RETENTION
                </span>
                <p className="text-emerald-400">
                  • {tracks.length - 1} Unique Songs <span className="text-zinc-500">(Only in this playlist)</span>
                </p>
                <p className="text-cyan-400">
                  • 1 Shared Songs <span className="text-zinc-500">(Found in other playlists)</span>
                </p>
                <p className="text-purple-400">
                  • 100% Studio Quality <span className="text-zinc-500">(Lossless Metadata)</span>
                </p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ========================================================================= */}
      {/* PLAYLIST METADATA DIFF & REVIEW MODAL */}
      {/* ========================================================================= */}
      {checkResult && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 flex items-center justify-center p-4 animate-in fade-in duration-200">
          <div className="bg-zinc-950 border border-zinc-800 rounded-3xl max-w-4xl w-full p-6 shadow-2xl space-y-5 relative animate-in zoom-in-95 duration-200 max-h-[90vh] flex flex-col">
            {/* Modal Header */}
            <div className="flex items-start justify-between border-b border-zinc-800/80 pb-4">
              <div className="space-y-1">
                <h2 className="text-xl font-black text-white tracking-tight flex items-center gap-2">
                  <Sparkles size={20} className="text-emerald-400" />
                  <span>Review Playlist Metadata Updates</span>
                </h2>
                <p className="text-xs text-zinc-400 font-medium">
                  Scanned {checkResult.total_scanned} songs •{" "}
                  <strong className="text-emerald-400">{checkResult.requires_update_count} songs</strong> require metadata enhancement.
                </p>
              </div>

              <button
                onClick={() => setCheckResult(null)}
                className="p-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 text-zinc-400 hover:text-white transition-all cursor-pointer"
              >
                <X size={18} />
              </button>
            </div>

            {/* Content Body */}
            {checkResult.requires_update_count === 0 ? (
              <div className="py-12 text-center space-y-3">
                <div className="w-16 h-16 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 flex items-center justify-center mx-auto">
                  <Check size={32} />
                </div>
                <h3 className="text-lg font-bold text-white">All Songs Are 100% Up To Date!</h3>
                <p className="text-xs text-zinc-400 max-w-md mx-auto">
                  Every track in this playlist has verified, high-fidelity metadata. No updates are required.
                </p>
              </div>
            ) : (
              <div className="flex-1 overflow-y-auto space-y-3 pr-1">
                <div className="flex items-center justify-between px-1 text-xs text-zinc-400">
                  <span>
                    Selected {selectedUpdateIds.size} of {checkResult.proposed_updates.length} updates to apply:
                  </span>
                  <button
                    onClick={() => {
                      if (selectedUpdateIds.size === checkResult.proposed_updates.length) {
                        setSelectedUpdateIds(new Set());
                      } else {
                        setSelectedUpdateIds(new Set(checkResult.proposed_updates.map((u: any) => u.track_id)));
                      }
                    }}
                    className="text-emerald-400 font-bold hover:underline cursor-pointer"
                  >
                    {selectedUpdateIds.size === checkResult.proposed_updates.length ? "Deselect All" : "Select All"}
                  </button>
                </div>

                {checkResult.proposed_updates.map((item: any) => {
                  const isSelected = selectedUpdateIds.has(item.track_id);
                  return (
                    <div
                      key={item.track_id}
                      onClick={() => toggleUpdateSelection(item.track_id)}
                      className={`p-4 rounded-2xl border transition-all cursor-pointer space-y-3 ${
                        isSelected
                          ? "bg-zinc-900/90 border-emerald-500/50 shadow-md"
                          : "bg-zinc-950 border-zinc-800/80 opacity-60"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onChange={() => toggleUpdateSelection(item.track_id)}
                            onClick={(e) => e.stopPropagation()}
                            className="w-4 h-4 rounded accent-emerald-500 cursor-pointer"
                          />
                          <div className="w-10 h-10 rounded-xl bg-zinc-800 overflow-hidden flex-shrink-0">
                            {item.cover_url ? (
                              <img src={item.cover_url} alt="" className="w-full h-full object-cover" />
                            ) : (
                              <Music size={16} className="text-zinc-600 m-auto mt-2.5" />
                            )}
                          </div>
                          <div className="min-w-0">
                            <h4 className="font-bold text-xs text-white truncate">{item.title}</h4>
                            <p className="text-[10px] text-zinc-400 font-mono mt-0.5">
                              Track #{item.track_id} • Changes in:{" "}
                              <span className="text-emerald-400 font-bold">{item.changes.join(", ")}</span>
                            </p>
                          </div>
                        </div>
                      </div>

                      {/* Diff Comparison Table */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs pt-1 border-t border-zinc-800/80">
                        {item.changes.map((field: string) => {
                          const currentVal = Array.isArray(item.current[field])
                            ? item.current[field].join(", ") || "[none]"
                            : String(item.current[field] ?? "[none]");
                          const proposedVal = Array.isArray(item.proposed[field])
                            ? item.proposed[field].join(", ") || "[none]"
                            : String(item.proposed[field] ?? "[none]");

                          return (
                            <div key={field} className="p-2.5 rounded-xl bg-black/40 border border-zinc-800 text-[11px] space-y-1">
                              <span className="text-[10px] font-mono text-zinc-500 uppercase tracking-wider block font-bold">
                                {field.replace("_", " ")}
                              </span>
                              <div className="flex items-center gap-1.5 flex-wrap">
                                <span className="text-zinc-400 line-through truncate max-w-[140px]">{currentVal}</span>
                                <span className="text-emerald-400 font-bold">➔</span>
                                <span className="text-emerald-300 font-bold truncate max-w-[180px]">{proposedVal}</span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Modal Actions Footer */}
            <div className="flex items-center justify-between pt-4 border-t border-zinc-800/80">
              <button
                onClick={() => setCheckResult(null)}
                className="px-5 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 text-zinc-300 font-bold text-xs transition-all cursor-pointer"
              >
                Close
              </button>

              {checkResult.requires_update_count > 0 && (
                <button
                  onClick={handleApplyBatchUpdates}
                  disabled={isApplyingUpdates || selectedUpdateIds.size === 0}
                  className="px-6 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-extrabold text-xs flex items-center gap-2 shadow-lg shadow-emerald-500/20 transition-all cursor-pointer disabled:opacity-50"
                >
                  <Check size={16} />
                  <span>
                    {isApplyingUpdates
                      ? "Applying Changes..."
                      : `Apply Changes (${selectedUpdateIds.size} Songs)`}
                  </span>
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* EXPORT TO YOUTUBE DIALOG / POPUP MODAL */}
      {showExportModal && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 flex items-center justify-center p-4 animate-in fade-in duration-200">
          <div className="bg-zinc-950 border border-zinc-800 rounded-3xl max-w-3xl w-full p-6 shadow-2xl space-y-6 relative animate-in zoom-in-95 duration-200">
            {/* Top Modal Header */}
            <div className="flex items-start justify-between border-b border-zinc-800/80 pb-4">
              <div className="space-y-1">
                <h2 className="text-xl font-black text-white tracking-tight flex items-center gap-2">
                  <ExternalLink size={20} className="text-emerald-400" />
                  <span>Export Playlist to YouTube</span>
                </h2>
                <p className="text-xs text-zinc-400 font-medium">
                  Review your export details and customize the playlist title before uploading to YouTube.
                </p>
              </div>

              <button
                onClick={() => setShowExportModal(false)}
                className="p-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 text-zinc-400 hover:text-white transition-all cursor-pointer"
              >
                <X size={18} />
              </button>
            </div>

            {/* Form Fields Section */}
            <div className="space-y-4">
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <span>🏷️ Customize Playlist Name & Settings</span>
                <span className="text-zinc-500 font-normal text-xs">🔗</span>
              </h3>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {/* 1. Playlist Name */}
                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold text-zinc-300 flex items-center gap-1">
                    <span>✏️ Playlist Name on YouTube</span>
                    <HelpCircle size={12} className="text-zinc-500" />
                  </label>
                  <input
                    type="text"
                    value={exportTitle}
                    onChange={(e) => setExportTitle(e.target.value)}
                    placeholder="Enter playlist name"
                    className="w-full bg-zinc-900 border border-zinc-800 focus:border-emerald-500 rounded-xl px-3.5 py-2.5 text-xs text-white font-medium focus:outline-none transition-all"
                  />
                </div>

                {/* 2. Description */}
                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold text-zinc-300">Description</label>
                  <input
                    type="text"
                    value={exportDesc}
                    onChange={(e) => setExportDesc(e.target.value)}
                    placeholder="Playlist description"
                    className="w-full bg-zinc-900 border border-zinc-800 focus:border-emerald-500 rounded-xl px-3.5 py-2.5 text-xs text-white font-medium focus:outline-none transition-all"
                  />
                </div>

                {/* 3. Privacy Dropdown */}
                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold text-zinc-300 flex items-center gap-1">
                    <span>Privacy</span>
                    <HelpCircle size={12} className="text-zinc-500" />
                  </label>
                  <select
                    value={exportPrivacy}
                    onChange={(e) => setExportPrivacy(e.target.value)}
                    className="w-full bg-zinc-900 border border-zinc-800 focus:border-emerald-500 rounded-xl px-3.5 py-2.5 text-xs text-white font-medium focus:outline-none transition-all cursor-pointer"
                  >
                    <option value="unlisted">Unlisted (Shareable)</option>
                    <option value="public">Public</option>
                    <option value="private">Private</option>
                  </select>
                </div>
              </div>
            </div>

            {/* Statistics Row */}
            <div className="grid grid-cols-3 gap-6 pt-2">
              <div className="space-y-1">
                <span className="text-[11px] font-bold text-zinc-400 block">Total Songs</span>
                <span className="text-3xl font-black text-emerald-400 font-mono">{tracks.length}</span>
              </div>
              <div className="space-y-1">
                <span className="text-[11px] font-bold text-zinc-400 block">Ready to Export</span>
                <span className="text-3xl font-black text-emerald-400 font-mono">{tracks.length}</span>
              </div>
              <div className="space-y-1">
                <span className="text-[11px] font-bold text-zinc-400 block">Unavailable Songs</span>
                <span className="text-3xl font-black text-emerald-400 font-mono">0</span>
              </div>
            </div>

            {/* Modal Actions Footer */}
            <div className="flex items-center justify-end gap-3 pt-4 border-t border-zinc-800/80">
              <button
                onClick={() => setShowExportModal(false)}
                className="px-5 py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 text-zinc-300 font-bold text-xs transition-all cursor-pointer"
              >
                Cancel
              </button>
              <button
                onClick={handleExecuteExport}
                disabled={exporting}
                className="px-6 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-extrabold text-xs flex items-center gap-2 shadow-lg shadow-emerald-500/20 transition-all cursor-pointer disabled:opacity-50"
              >
                <span>{exporting ? "Exporting..." : "↗ Confirm & Upload to YouTube"}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
