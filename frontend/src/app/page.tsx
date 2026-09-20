"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { fetchApi } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";
import { Sparkles, Play, Zap, Compass, Download, Music2, ArrowUpRight, Flame } from "lucide-react";

interface Playlist {
  playlist_id: number;
  name: string;
  description: string;
  origin_type: string;
  track_count: number;
  covers?: string[];
}

export default function HomePage() {
  const { playTrack } = usePlayer();
  const [recentPlaylists, setRecentPlaylists] = useState<Playlist[]>([]);
  const [spotlightTracks, setSpotlightTracks] = useState<Track[]>([]);
  const [dynamicMixes, setDynamicMixes] = useState<any[]>([]);
  const [stats, setStats] = useState({ tracks: 0, playlists: 0 });
  const [loading, setLoading] = useState(true);

  // Vibe Recommendations State
  const [recommendations, setRecommendations] = useState<any[]>([]);
  const [activeVibe, setActiveVibe] = useState("chill");
  const [loadingRecs, setLoadingRecs] = useState(true);

  useEffect(() => {
    async function loadHomeData() {
      try {
        const [plRes, tracksRes, healthRes, mixesRes] = await Promise.all([
          fetchApi<any>("/library/playlists"),
          fetchApi<any>("/library/tracks?limit=10"),
          fetchApi<any>("/admin/health"),
          fetchApi<any>("/intelligence/dynamic-mixes").catch(() => ({ mixes: [] })),
        ]);
        setRecentPlaylists(plRes.playlists || []);
        setSpotlightTracks(tracksRes.tracks || []);
        setStats({ tracks: healthRes.track_count || 0, playlists: healthRes.playlist_count || 0 });
        setDynamicMixes(mixesRes.mixes || []);
      } catch (err) {
        console.error("Error loading home view:", err);
      } finally {
        setLoading(false);
      }
    }
    loadHomeData();
  }, []);

  useEffect(() => {
    async function loadRecs() {
      setLoadingRecs(true);
      try {
        const res = await fetchApi<any>(`/intelligence/recommendations?vibe=${encodeURIComponent(activeVibe)}&limit=9`);
        setRecommendations(res.recommendations || []);
      } catch (err) {
        console.error("Failed to load recommendations:", err);
      } finally {
        setLoadingRecs(false);
      }
    }
    loadRecs();
  }, [activeVibe]);

  const vibes = [
    { id: "chill", label: "☕ Acoustic Chill" },
    { id: "energetic", label: "⚡ High Energy" },
    { id: "melancholic", label: "🌧️ Melancholic Monsoon" },
    { id: "focus", label: "🧠 Deep Focus" },
    { id: "party", label: "🎉 Dance Party" },
  ];

  return (
    <div className="space-y-8 max-w-7xl mx-auto pb-16">
      {/* Time-Aware Hero Section */}
      <div className="p-8 rounded-3xl bg-gradient-to-r from-emerald-950/40 via-zinc-900 to-black border border-emerald-500/20 shadow-2xl relative overflow-hidden">
        <div className="absolute right-0 top-0 w-96 h-96 bg-emerald-500/10 rounded-full blur-3xl -mr-20 -mt-20 pointer-events-none" />
        <div className="relative z-10 space-y-4">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-xs font-bold">
            <Sparkles size={14} />
            <span>PMIS 2.0 Personalized Experience</span>
          </div>
          <h1 className="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
            Good Evening, Welcome back to <span className="text-emerald-400">Mizaaj</span>
          </h1>
          <p className="text-zinc-400 text-sm max-w-2xl">
            Your personal music vault is active with <strong className="text-white">{stats.tracks} tracks</strong> across{" "}
            <strong className="text-white">{stats.playlists} playlists</strong>.
          </p>

          {/* Quick Action Pills */}
          <div className="flex flex-wrap gap-3 pt-2">
            <button
              onClick={() => spotlightTracks.length > 0 && playTrack(spotlightTracks[0], spotlightTracks)}
              className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center gap-2 shadow-[0_4px_16px_rgba(16,185,129,0.4)] transition-all cursor-pointer"
            >
              <Zap size={16} className="fill-black" />
              <span>⚡ Start Smart Queue</span>
            </button>
            <Link
              href="/discover"
              className="px-4 py-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-white font-semibold text-xs flex items-center gap-2 transition-all"
            >
              <Compass size={16} className="text-cyan-400" />
              <span>✨ Discover AI Playlist Studio</span>
            </Link>
            <Link
              href="/ingestion"
              className="px-4 py-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-white font-semibold text-xs flex items-center gap-2 transition-all"
            >
              <Download size={16} className="text-amber-400" />
              <span>📥 Import YouTube Links</span>
            </Link>
          </div>
        </div>
      </div>

      {/* Made For You Mixes */}
      <section className="space-y-4">
        <h2 className="text-xl font-extrabold text-white tracking-tight flex items-center justify-between">
          <span>Made For You</span>
          <span className="text-xs font-semibold text-zinc-500 uppercase tracking-wider">Dynamic Mixes</span>
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {dynamicMixes.length > 0 ? (
            dynamicMixes.map((mix: any, idx: number) => {
              const tagColors = [
                "text-indigo-400 bg-indigo-500/10 border-indigo-500/20",
                "text-amber-400 bg-amber-500/10 border-amber-500/20",
                "text-cyan-400 bg-cyan-500/10 border-cyan-500/20",
              ];
              const tagStyle = tagColors[idx % tagColors.length];

              return (
                <div key={mix.id || idx} className="p-5 rounded-2xl glass-card flex flex-col justify-between group">
                  <div>
                    <span className={`text-[10px] font-extrabold tracking-wider uppercase border px-2 py-0.5 rounded-md ${tagStyle}`}>
                      {mix.tag}
                    </span>
                    <h3 className="text-lg font-bold text-white mt-3 group-hover:text-emerald-400 transition-colors">
                      {mix.title}
                    </h3>
                    <p className="text-xs text-zinc-400 mt-1">{mix.description}</p>
                  </div>
                  <button
                    onClick={() => mix.tracks && mix.tracks.length > 0 && playTrack(mix.tracks[0], mix.tracks)}
                    className="mt-6 w-full py-2 rounded-xl bg-zinc-900 hover:bg-emerald-500 hover:text-black border border-zinc-800 text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer"
                  >
                    <Play size={14} className="fill-current" />
                    <span>Listen Now ({mix.tracks ? mix.tracks.length : 0} tracks)</span>
                  </button>
                </div>
              );
            })
          ) : (
            <>
              {/* Fallback Mix Card 1: Artist Spotlight */}
              <div className="p-5 rounded-2xl glass-card flex flex-col justify-between group">
                <div>
                  <span className="text-[10px] font-extrabold text-indigo-400 tracking-wider uppercase bg-indigo-500/10 border border-indigo-500/20 px-2 py-0.5 rounded-md">
                    🌟 Artist Spotlight
                  </span>
                  <h3 className="text-lg font-bold text-white mt-3 group-hover:text-emerald-400 transition-colors">
                    Best of Collected Favorites
                  </h3>
                  <p className="text-xs text-zinc-400 mt-1">Handpicked spotlight from your top listened artists in vault.</p>
                </div>
                <button
                  onClick={() => spotlightTracks.length > 0 && playTrack(spotlightTracks[0], spotlightTracks)}
                  className="mt-6 w-full py-2 rounded-xl bg-zinc-900 hover:bg-emerald-500 hover:text-black border border-zinc-800 text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer"
                >
                  <Play size={14} className="fill-current" />
                  <span>Listen Now</span>
                </button>
              </div>

              {/* Fallback Mix Card 2: Signature Vibe */}
              <div className="p-5 rounded-2xl glass-card flex flex-col justify-between group">
                <div>
                  <span className="text-[10px] font-extrabold text-amber-400 tracking-wider uppercase bg-amber-500/10 border border-amber-500/20 px-2 py-0.5 rounded-md">
                    🔥 Signature Vibe
                  </span>
                  <h3 className="text-lg font-bold text-white mt-3 group-hover:text-emerald-400 transition-colors">
                    Monsoon Acoustic Chill
                  </h3>
                  <p className="text-xs text-zinc-400 mt-1">Smooth acoustic vibes derived directly from your Music DNA.</p>
                </div>
                <button
                  onClick={() => spotlightTracks.length > 0 && playTrack(spotlightTracks[0], spotlightTracks)}
                  className="mt-6 w-full py-2 rounded-xl bg-zinc-900 hover:bg-emerald-500 hover:text-black border border-zinc-800 text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer"
                >
                  <Play size={14} className="fill-current" />
                  <span>Listen Now</span>
                </button>
              </div>

              {/* Fallback Mix Card 3: Nostalgia Era */}
              <div className="p-5 rounded-2xl glass-card flex flex-col justify-between group">
                <div>
                  <span className="text-[10px] font-extrabold text-cyan-400 tracking-wider uppercase bg-cyan-500/10 border border-cyan-500/20 px-2 py-0.5 rounded-md">
                    ⏳ Nostalgia Era
                  </span>
                  <h3 className="text-lg font-bold text-white mt-3 group-hover:text-emerald-400 transition-colors">
                    2000s Bollywood Golden Hits
                  </h3>
                  <p className="text-xs text-zinc-400 mt-1">Deep retrospective cuts from your favorite release decades.</p>
                </div>
                <button
                  onClick={() => spotlightTracks.length > 0 && playTrack(spotlightTracks[0], spotlightTracks)}
                  className="mt-6 w-full py-2 rounded-xl bg-zinc-900 hover:bg-emerald-500 hover:text-black border border-zinc-800 text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer"
                >
                  <Play size={14} className="fill-current" />
                  <span>Listen Now</span>
                </button>
              </div>
            </>
          )}
        </div>
      </section>

      {/* 🧭 VIBE MATCH RECOMMENDATIONS (Moved to Home Page) */}
      <section className="space-y-4">
        <h2 className="text-xl font-extrabold text-white tracking-tight flex items-center gap-2">
          <Flame className="text-amber-400" size={20} />
          <span>Vibe Match Candidates</span>
        </h2>

        {/* Vibe Pills */}
        <div className="flex flex-wrap items-center gap-2">
          {vibes.map((v) => (
            <button
              key={v.id}
              onClick={() => setActiveVibe(v.id)}
              className={`px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer ${
                activeVibe === v.id
                  ? "bg-amber-500 text-black shadow-md"
                  : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
              }`}
            >
              {v.label}
            </button>
          ))}
        </div>

        {/* Recommendations Cards Grid */}
        {loadingRecs ? (
          <div className="p-8 rounded-2xl glass-card text-center text-zinc-500 text-xs">Computing affinity scores...</div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
            {recommendations.map((rec) => (
              <div key={rec.track_id} className="p-4 rounded-2xl glass-card flex items-center gap-4 group">
                <div className="w-14 h-14 rounded-xl bg-zinc-900 overflow-hidden flex-shrink-0 relative border border-zinc-800">
                  {rec.cover_url ? (
                    <img src={rec.cover_url} alt="" className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center text-zinc-600 font-bold">🎵</div>
                  )}
                  <button
                    onClick={() => playTrack(rec, recommendations)}
                    className="absolute inset-0 bg-black/40 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity cursor-pointer"
                  >
                    <Play size={16} className="fill-white text-white" />
                  </button>
                </div>

                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-extrabold text-amber-400 bg-amber-500/10 border border-amber-500/20 px-1.5 py-0.5 rounded">
                      {rec.match_score || 95}% Match
                    </span>
                    <span className="text-[10px] text-zinc-500">{rec.genre || "Music"}</span>
                  </div>
                  <h4 className="font-bold text-xs text-white truncate mt-1 group-hover:text-amber-400 transition-colors">
                    {rec.clean_title}
                  </h4>
                  <p className="text-[11px] text-zinc-400 truncate">{rec.primary_artist || "Unknown Artist"}</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Recent Playlists Grid */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-xl font-extrabold text-white tracking-tight">Your Playlists</h2>
          <Link href="/library/playlists" className="text-xs font-bold text-emerald-400 hover:underline flex items-center gap-1">
            <span>View All</span>
            <ArrowUpRight size={14} />
          </Link>
        </div>

        {recentPlaylists.length === 0 ? (
          <div className="p-8 rounded-2xl glass-card text-center text-zinc-500 text-xs">
            No playlists found. Create your first playlist in Playlist Studio!
          </div>
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
            {recentPlaylists.map((pl) => (
              <Link
                key={pl.playlist_id}
                href={`/library/playlists/${pl.playlist_id}`}
                className="p-4 rounded-2xl glass-card group flex flex-col justify-between hover:-translate-y-1 transition-all"
              >
                <div className="w-full aspect-square rounded-xl bg-zinc-900 border border-zinc-800 overflow-hidden mb-3 relative flex items-center justify-center">
                  {pl.covers && pl.covers.length >= 4 ? (
                    <div className="grid grid-cols-2 grid-rows-2 w-full h-full gap-0.5">
                      {pl.covers.map((c, i) => (
                        <img key={i} src={c} alt="" className="w-full h-full object-cover" />
                      ))}
                    </div>
                  ) : pl.covers && pl.covers.length > 0 ? (
                    <img src={pl.covers[0]} alt="" className="w-full h-full object-cover" />
                  ) : (
                    <Music2 size={32} className="text-zinc-600" />
                  )}
                  <div className="absolute inset-0 bg-black/40 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity">
                    <div className="w-10 h-10 rounded-full bg-emerald-500 text-black flex items-center justify-center shadow-lg">
                      <Play size={18} className="fill-black ml-0.5" />
                    </div>
                  </div>
                </div>
                <div>
                  <h4 className="font-bold text-sm text-white truncate group-hover:text-emerald-400 transition-colors">
                    {pl.name}
                  </h4>
                  <p className="text-[11px] text-zinc-400 truncate mt-0.5">
                    {pl.track_count} tracks • {pl.origin_type || "Custom"}
                  </p>
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
