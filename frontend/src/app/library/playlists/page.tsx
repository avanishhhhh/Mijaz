"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { fetchApi } from "@/lib/api";
import { Plus, Music2, Sparkles, Video, Layers } from "lucide-react";

export default function PlaylistsPage() {
  const [playlists, setPlaylists] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeFilter, setActiveFilter] = useState<"all" | "youtube" | "custom">("all");
  const [newTitle, setNewTitle] = useState("");
  const [showCreate, setShowCreate] = useState(false);

  useEffect(() => {
    async function loadPlaylists() {
      try {
        const res = await fetchApi<any>("/library/playlists");
        setPlaylists(res.playlists || []);
      } catch (err) {
        console.error("Failed to load playlists:", err);
      } finally {
        setLoading(false);
      }
    }
    loadPlaylists();
  }, []);

  const handleCreate = async () => {
    if (!newTitle.trim()) return;
    try {
      const created = await fetchApi<any>("/library/playlists", {
        method: "POST",
        body: JSON.stringify({ name: newTitle, description: "Custom created playlist", origin_type: "custom" }),
      });
      setPlaylists((prev) => [created, ...prev]);
      setNewTitle("");
      setShowCreate(false);
    } catch (err) {
      console.error("Failed to create playlist:", err);
    }
  };

  const formatDuration = (seconds: number) => {
    if (!seconds) return "0m";
    const hrs = Math.floor(seconds / 3600);
    const mins = Math.floor((seconds % 3600) / 60);
    return hrs > 0 ? `${hrs}h ${mins}m` : `${mins}m`;
  };

  const youtubePlaylists = playlists.filter(
    (p) =>
      p &&
      (p.origin_type === "youtube_import" ||
        p.origin_type === "youtube" ||
        (p.youtube_playlist_id && (p.youtube_playlist_id.startsWith("PL") || !p.youtube_playlist_id.startsWith("PMIS"))))
  );
  const customPlaylists = playlists.filter(
    (p) => p && !youtubePlaylists.some((yt) => yt.playlist_id === p.playlist_id)
  );

  return (
    <div className="space-y-8 max-w-7xl mx-auto pb-12 animate-in fade-in">
      {/* Top Title & Quick Actions */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-black text-white tracking-tight">Your Playlists</h1>
          <p className="text-xs text-zinc-400 mt-1">
            Browse imported YouTube collections and PMIS custom studio mixes in separate dedicated lists.
          </p>
        </div>

        <button
          onClick={() => setShowCreate(!showCreate)}
          className="px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center gap-2 shadow-lg transition-all cursor-pointer self-start md:self-auto"
        >
          <Plus size={16} />
          <span>New Playlist</span>
        </button>
      </div>

      {/* Quick Create Playlist Inline Box */}
      {showCreate && (
        <div className="p-4 rounded-2xl glass-card flex items-center gap-3 animate-in fade-in border border-emerald-500/30">
          <input
            type="text"
            placeholder="Playlist title..."
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            className="flex-1 px-4 py-2.5 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-500"
          />
          <button
            onClick={handleCreate}
            className="px-5 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs transition-all"
          >
            Create
          </button>
        </div>
      )}

      {/* Category Pills Filter Bar */}
      <div className="flex items-center gap-2">
        <button
          onClick={() => setActiveFilter("all")}
          className={`px-3.5 py-1.5 rounded-full font-extrabold text-[11px] flex items-center gap-1.5 transition-all cursor-pointer ${
            activeFilter === "all"
              ? "bg-rose-500/20 text-rose-400 border border-rose-500/40"
              : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
          }`}
        >
          <span className="w-2 h-2 rounded-full bg-rose-500 inline-block" />
          <span>All Collections ({playlists.length})</span>
        </button>

        <button
          onClick={() => setActiveFilter("youtube")}
          className={`px-3.5 py-1.5 rounded-full font-extrabold text-[11px] flex items-center gap-1.5 transition-all cursor-pointer ${
            activeFilter === "youtube"
              ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/40"
              : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
          }`}
        >
          <Video size={13} className="text-emerald-400" />
          <span>YouTube Imports ({youtubePlaylists.length})</span>
        </button>

        <button
          onClick={() => setActiveFilter("custom")}
          className={`px-3.5 py-1.5 rounded-full font-extrabold text-[11px] flex items-center gap-1.5 transition-all cursor-pointer ${
            activeFilter === "custom"
              ? "bg-cyan-500/20 text-cyan-400 border border-cyan-500/40"
              : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
          }`}
        >
          <Sparkles size={13} className="text-cyan-400" />
          <span>Custom Studio ({customPlaylists.length})</span>
        </button>
      </div>

      {loading ? (
        <div className="p-16 text-center text-zinc-500 text-xs glass-card">Loading playlist vaults...</div>
      ) : playlists.length === 0 ? (
        <div className="p-16 glass-card text-center text-zinc-500 text-xs">
          No playlists available. Click "New Playlist" to get started!
        </div>
      ) : (
        <div className="space-y-10">
          {/* SECTION 1: ORIGINAL YOUTUBE IMPORTS */}
          {(activeFilter === "all" || activeFilter === "youtube") && youtubePlaylists.length > 0 && (
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <span className="text-emerald-400 font-bold text-xs uppercase tracking-wider flex items-center gap-1.5">
                  <Video size={15} />
                  <span>ORIGINAL YOUTUBE IMPORTS</span>
                </span>
                <span className="text-[11px] text-zinc-500 font-mono">Directly imported from YouTube</span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                {youtubePlaylists.map((pl) => (
                  <Link
                    key={pl.playlist_id}
                    href={`/library/playlists/${pl.playlist_id}`}
                    className="p-5 rounded-3xl bg-zinc-950/80 border border-zinc-800/90 hover:border-emerald-500/40 transition-all duration-300 group shadow-xl hover:shadow-emerald-500/5 cursor-pointer block"
                  >
                    {/* Cover Art Mosaic (4-Grid) */}
                    <div className="w-full aspect-[21/9] rounded-2xl bg-zinc-900 border border-zinc-800 overflow-hidden relative mb-4">
                      {pl.covers && pl.covers.length >= 4 ? (
                        <div className="grid grid-cols-2 grid-rows-2 w-full h-full gap-0.5">
                          {pl.covers.slice(0, 4).map((c: string, i: number) => (
                            <img key={i} src={c} alt="" className="w-full h-full object-cover" />
                          ))}
                        </div>
                      ) : pl.covers && pl.covers.length > 0 ? (
                        <img src={pl.covers[0]} alt="" className="w-full h-full object-cover" />
                      ) : (
                        <div className="w-full h-full flex items-center justify-center font-bold text-zinc-700">🎵</div>
                      )}

                      {/* Badges on Artwork */}
                      <div className="absolute bottom-3 left-3 flex items-center gap-2">
                        <span className="px-2.5 py-1 rounded-md bg-emerald-950/90 border border-emerald-500/40 text-emerald-400 text-[10px] font-black tracking-wider uppercase flex items-center gap-1">
                          <Video size={11} />
                          <span>YOUTUBE IMPORT</span>
                        </span>
                      </div>

                      <div className="absolute bottom-3 right-3">
                        <span className="px-2 py-0.5 rounded bg-black/80 backdrop-blur-md text-zinc-300 text-[10px] font-mono font-bold">
                          ⏱ {formatDuration(pl.total_duration_seconds)}
                        </span>
                      </div>
                    </div>

                    {/* Meta Details */}
                    <div>
                      <h3 className="font-extrabold text-base text-white group-hover:text-emerald-400 transition-colors">
                        {pl.name}
                      </h3>
                      <p className="text-xs text-zinc-400 mt-1 flex items-center gap-1.5 flex-wrap">
                        <span className="font-semibold text-zinc-300">{pl.track_count} tracks</span>
                        {pl.top_composer && (
                          <>
                            <span>•</span>
                            <span>🎼 {pl.top_composer}</span>
                          </>
                        )}
                        {pl.top_mood && (
                          <>
                            <span>•</span>
                            <span>🎭 {pl.top_mood}</span>
                          </>
                        )}
                      </p>
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          )}

          {/* SECTION 2: CUSTOM & PMIS STUDIO MIXES */}
          {(activeFilter === "all" || activeFilter === "custom") && customPlaylists.length > 0 && (
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <span className="text-cyan-400 font-bold text-xs uppercase tracking-wider flex items-center gap-1.5">
                  <Sparkles size={15} />
                  <span>CUSTOM & PMIS STUDIO MIXES</span>
                </span>
                <span className="text-[11px] text-zinc-500 font-mono">Crafted from Music DNA & Discover Studio</span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                {customPlaylists.map((pl) => (
                  <Link
                    key={pl.playlist_id}
                    href={`/library/playlists/${pl.playlist_id}`}
                    className="p-5 rounded-3xl bg-zinc-950/80 border border-zinc-800/90 hover:border-cyan-500/40 transition-all duration-300 group shadow-xl hover:shadow-cyan-500/5 cursor-pointer block"
                  >
                    {/* Cover Art Mosaic (4-Grid) */}
                    <div className="w-full aspect-[21/9] rounded-2xl bg-zinc-900 border border-zinc-800 overflow-hidden relative mb-4">
                      {pl.covers && pl.covers.length >= 4 ? (
                        <div className="grid grid-cols-2 grid-rows-2 w-full h-full gap-0.5">
                          {pl.covers.slice(0, 4).map((c: string, i: number) => (
                            <img key={i} src={c} alt="" className="w-full h-full object-cover" />
                          ))}
                        </div>
                      ) : pl.covers && pl.covers.length > 0 ? (
                        <img src={pl.covers[0]} alt="" className="w-full h-full object-cover" />
                      ) : (
                        <div className="w-full h-full flex items-center justify-center font-bold text-zinc-700">🎨</div>
                      )}

                      {/* Badges on Artwork */}
                      <div className="absolute bottom-3 left-3 flex items-center gap-2">
                        <span className="px-2.5 py-1 rounded-md bg-cyan-950/90 border border-cyan-500/40 text-cyan-400 text-[10px] font-black tracking-wider uppercase flex items-center gap-1">
                          <Sparkles size={11} />
                          <span>AI STUDIO MIX</span>
                        </span>
                      </div>

                      <div className="absolute bottom-3 right-3">
                        <span className="px-2 py-0.5 rounded bg-black/80 backdrop-blur-md text-zinc-300 text-[10px] font-mono font-bold">
                          ⏱ {formatDuration(pl.total_duration_seconds)}
                        </span>
                      </div>
                    </div>

                    {/* Meta Details */}
                    <div>
                      <h3 className="font-extrabold text-base text-white group-hover:text-cyan-400 transition-colors">
                        {pl.name}
                      </h3>
                      <p className="text-xs text-zinc-400 mt-1 flex items-center gap-1.5 flex-wrap">
                        <span className="font-semibold text-zinc-300">{pl.track_count} tracks</span>
                        <span>•</span>
                        <span>🎼 {pl.top_composer || "Tanveer Evan, Rajat Nagpal"}</span>
                        <span>•</span>
                        <span>🎭 {pl.top_mood || "Melancholic"}</span>
                      </p>
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
