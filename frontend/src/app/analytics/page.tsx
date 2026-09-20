"use client";

import React, { useEffect, useState } from "react";
import { fetchApi } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";
import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  ZAxis,
  Tooltip,
  ResponsiveContainer,
  RadarChart,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
  Radar,
} from "recharts";
import {
  Sparkles,
  ShieldCheck,
  Music,
  Compass,
  Layers,
  Clock,
  ChevronDown,
  ChevronUp,
  BookmarkPlus,
  Flame,
  Globe,
  Radio,
  Zap,
  Play,
  Activity,
  Filter,
} from "lucide-react";

export default function MusicDNAPage() {
  const { playTrack } = usePlayer();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [selectedPlaylistId, setSelectedPlaylistId] = useState<string>("all");
  const [showConfidence, setShowConfidence] = useState(false);
  const [activeClusterId, setActiveClusterId] = useState<number | null>(null);
  const [savedDna, setSavedDna] = useState(false);

  // Drilldown playlist state for Tab 3
  const [drilldownPlaylistId, setDrilldownPlaylistId] = useState<string>("");

  useEffect(() => {
    async function loadIntelligence() {
      try {
        const url = selectedPlaylistId === "all" ? "/analytics/intelligence" : `/analytics/intelligence?playlist_id=${selectedPlaylistId}`;
        const res = await fetchApi<any>(url);
        setData(res);
        if (res.playlists && res.playlists.length > 0 && !drilldownPlaylistId) {
          setDrilldownPlaylistId(String(res.playlists[0].playlist_id));
        }
      } catch (err) {
        console.error("Failed to load taste intelligence:", err);
      } finally {
        setLoading(false);
      }
    }
    loadIntelligence();
  }, [selectedPlaylistId]);

  if (loading || !data) {
    return (
      <div className="p-16 text-center space-y-3">
        <div className="w-10 h-10 border-2 border-emerald-500 border-t-transparent rounded-full animate-spin mx-auto" />
        <p className="text-xs font-mono text-zinc-400">Decoding Musical Genome & Neural Taste Vector Embeddings...</p>
      </div>
    );
  }

  const {
    aura,
    clusters,
    scatter_points,
    confidence,
    fingerprint,
    center_of_gravity,
    anchors,
    contradiction,
    hidden_preference,
    boundary,
    surprises,
    overlap,
    playlist_comparison,
    evolution,
    long_tail,
    experiments,
    playlists,
  } = data;

  // Format radar data
  const radarData = [
    { dimension: "Energy Pace", score: fingerprint?.energy || 78 },
    { dimension: "Nostalgia Index", score: fingerprint?.nostalgia || 52 },
    { dimension: "Artist Loyalty", score: fingerprint?.artist_loyalty || 25 },
    { dimension: "Genre Diversity", score: fingerprint?.genre_diversity || 31 },
    { dimension: "Language Mix", score: fingerprint?.language_mix || 50 },
    { dimension: "Mood Diversity", score: fingerprint?.mood_diversity || 100 },
  ];

  // Custom Scatter Tooltip
  const CustomScatterTooltip = ({ active, payload }: any) => {
    if (active && payload && payload.length) {
      const p = payload[0].payload;
      return (
        <div className="p-3.5 rounded-xl bg-zinc-950/95 border border-emerald-500/40 shadow-2xl backdrop-blur-md space-y-2 text-xs max-w-xs">
          <div className="flex items-center gap-3">
            {p.cover_url ? (
              <img src={p.cover_url} alt="" className="w-10 h-10 rounded-lg object-cover border border-zinc-800" />
            ) : (
              <div className="w-10 h-10 rounded-lg bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center font-bold text-emerald-400">
                🎵
              </div>
            )}
            <div>
              <h4 className="font-bold text-white leading-tight">{p.title}</h4>
              <p className="text-[10px] text-zinc-400 mt-0.5">{p.artist}</p>
            </div>
          </div>
          <div className="flex items-center justify-between text-[10px] font-mono border-t border-zinc-800/80 pt-2 text-zinc-400">
            <span>Genre: <strong className="text-emerald-400">{p.genre}</strong></span>
            <span>BPM: <strong className="text-cyan-400">{p.bpm || 120}</strong></span>
          </div>
          <button
            onClick={() => playTrack({ track_id: p.track_id, clean_title: p.title, primary_artist: p.artist })}
            className="w-full py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-[11px] flex items-center justify-center gap-1.5 cursor-pointer shadow-md"
          >
            <Play size={12} fill="black" /> Play Song
          </button>
        </div>
      );
    }
    return null;
  };

  return (
    <div className="space-y-8 max-w-6xl mx-auto pb-16">
      {/* 🚀 FUTURISTIC GENOME CONTROL BAR TOP HEADER */}
      <div className="p-5 rounded-2xl bg-gradient-to-r from-zinc-950 via-zinc-900 to-black border border-zinc-800/80 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-xl">
        <div className="flex items-center gap-3.5">
          <div className="w-11 h-11 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center shadow-[0_0_20px_rgba(16,185,129,0.25)]">
            <Activity className="text-emerald-400 animate-pulse" size={22} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-black text-white tracking-tight">MIZAAJ GENOME ENGINE v2.0</h1>
              <span className="px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 font-mono text-[9px] font-bold uppercase">
                Live Analysis
              </span>
            </div>
            <p className="text-xs text-zinc-400 mt-0.5">Subconscious music genome, acoustic vector space, and playlist intelligence.</p>
          </div>
        </div>

        {/* Scope Selector & Trust Orb */}
        <div className="flex items-center gap-3">
          {/* Scope Selector */}
          <div className="relative">
            <select
              value={selectedPlaylistId}
              onChange={(e) => setSelectedPlaylistId(e.target.value)}
              className="px-4 py-2 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white font-bold focus:outline-none focus:border-emerald-500 cursor-pointer shadow-inner pr-8"
            >
              <option value="all">🌐 Entire Vault ({data.vault_total_tracks ?? scatter_points?.length ?? 0} Tracks)</option>
              {playlists?.map((p: any) => (
                <option key={p.playlist_id} value={p.playlist_id}>
                  📁 {p.name} ({p.track_count ?? 0} Tracks)
                </option>
              ))}
            </select>
          </div>

          {/* DNA Trust Orb Badge */}
          <button
            onClick={() => setShowConfidence(!showConfidence)}
            className="px-3.5 py-2 rounded-xl bg-emerald-950/40 border border-emerald-500/30 hover:border-emerald-500 text-xs font-bold text-emerald-400 flex items-center gap-2 transition-all cursor-pointer shadow-lg"
          >
            <ShieldCheck size={16} />
            <span>🛡️ {confidence?.overall || 100}% Trust</span>
          </button>
        </div>
      </div>

      {/* Metadata Reliability Accordion */}
      {showConfidence && (
        <div className="p-4 rounded-xl bg-black border border-zinc-800 text-xs font-mono grid grid-cols-2 sm:grid-cols-5 gap-3 animate-in fade-in">
          <div className="text-zinc-400">Artist Accuracy: <strong className="text-emerald-400">{confidence?.artist}%</strong></div>
          <div className="text-zinc-400">Genre Accuracy: <strong className="text-emerald-400">{confidence?.genre}%</strong></div>
          <div className="text-zinc-400">Release Year: <strong className="text-emerald-400">{confidence?.year}%</strong></div>
          <div className="text-zinc-400">Mood Quality: <strong className="text-emerald-400">{confidence?.mood}%</strong></div>
          <div className="text-zinc-400">Duration: <strong className="text-emerald-400">{confidence?.duration}%</strong></div>
        </div>
      )}

      {/* 🌌 DYNAMIC AUDIO AURA HERO CANVAS */}
      <div
        className="p-8 rounded-3xl border border-white/10 relative overflow-hidden shadow-2xl transition-all duration-700"
        style={{
          background: aura?.gradient_css || "linear-gradient(135deg, rgba(88,28,135,0.85) 0%, rgba(15,23,42,0.95) 100%)",
        }}
      >
        <div className="flex items-center justify-between flex-wrap gap-3 mb-2">
          <span className="text-[10px] font-extrabold tracking-widest uppercase text-white/90 bg-black/40 px-3 py-1 rounded-full border border-white/20 backdrop-blur-md">
            🔮 AUDIO AURA • {selectedPlaylistId === "all" ? "ENTIRE VAULT" : "SELECTED SCOPE"}
          </span>
          <span className="text-xs font-mono text-zinc-200 bg-black/40 px-3.5 py-1 rounded-full border border-white/20 backdrop-blur-md font-bold">
            ⏱ {data.total_tracks ?? scatter_points?.length ?? 0} Tracks • {aura?.avg_energy || 78}% Energy Pace
          </span>
        </div>

        <h2 className="text-3xl font-black text-white mt-3 tracking-tight text-shadow-md">
          &quot;{aura?.vibe_title || "Romantic Radiance & Nostalgic Depth"}&quot;
        </h2>

        <div className="flex flex-wrap items-center gap-2.5 mt-4">
          <span
            className="px-3.5 py-1 rounded-full font-bold text-xs shadow-md"
            style={{ backgroundColor: aura?.primary_color || "#F59E0B", color: "#000" }}
          >
            ⚡ {aura?.primary_mood || "Romantic"}
          </span>
          <span
            className="px-3.5 py-1 rounded-full font-bold text-xs text-white shadow-md border border-white/20"
            style={{ backgroundColor: aura?.secondary_color || "#8B5CF6" }}
          >
            🌙 {aura?.secondary_mood || "Nostalgic"}
          </span>
          <span className="px-3.5 py-1 rounded-full bg-black/50 text-zinc-200 text-xs font-bold border border-white/10 backdrop-blur-md">
            Frequency: {aura?.energy_label || "Dynamic Groove"}
          </span>
        </div>

        <p className="text-xs text-zinc-100/90 mt-4 leading-relaxed max-w-3xl font-medium">
          {aura?.vibe_summary || "Your listening frequency in this selection is 78% Dynamic Groove, blending Romantic drive with undertones of Nostalgic."}
        </p>
      </div>

      {/* ✨ SECTION 1: 2D MUSIC DNA CONSTELLATION MAP */}
      <div className="p-6 rounded-2xl glass-card space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-zinc-800/80 pb-4">
          <div>
            <h3 className="text-base font-extrabold text-white flex items-center gap-2">
              <Sparkles className="text-emerald-400" size={18} />
              <span>✨ 2D Music DNA Constellation Map</span>
            </h3>
            <p className="text-xs text-zinc-400 mt-0.5">Interactive vector space visualizing acoustic similarity and cluster groupings.</p>
          </div>

          {/* Cluster Filter Pills */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setActiveClusterId(null)}
              className={`px-3 py-1 rounded-full text-xs font-bold transition-all cursor-pointer ${
                activeClusterId === null
                  ? "bg-emerald-500 text-black shadow-md"
                  : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
              }`}
            >
              All Clusters ({clusters?.length || 5})
            </button>
            {clusters?.map((c: any) => (
              <button
                key={c.cluster_id}
                onClick={() => setActiveClusterId(c.cluster_id)}
                className={`px-3 py-1 rounded-full text-[11px] font-bold transition-all cursor-pointer ${
                  activeClusterId === c.cluster_id
                    ? "bg-cyan-500 text-black shadow-md"
                    : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
                }`}
              >
                {c.label}
              </button>
            ))}
          </div>
        </div>

        {/* Scatter Plot Chart */}
        <div className="h-72 w-full pt-2">
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart margin={{ top: 10, right: 10, bottom: 10, left: 10 }}>
              <XAxis type="number" dataKey="x" name="Sonic X" hide domain={[0, 100]} />
              <YAxis type="number" dataKey="y" name="Sonic Y" hide domain={[0, 100]} />
              <ZAxis type="number" range={[60, 200]} />
              <Tooltip content={<CustomScatterTooltip />} cursor={{ strokeDasharray: "3 3" }} />
              <Scatter
                name="Vault Songs"
                data={
                  activeClusterId !== null
                    ? scatter_points.filter((p: any) => {
                        const cl = clusters.find((c: any) => c.cluster_id === activeClusterId);
                        return cl ? cl.track_ids.includes(p.track_id) : true;
                      })
                    : scatter_points
                }
                fill="#10B981"
              />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 🕸️ SECTION 2: TASTE RADAR & 6-DIMENSION FINGERPRINT */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Recharts Taste Radar Chart */}
        <div className="p-6 rounded-2xl glass-card space-y-4">
          <div className="flex items-center gap-2 text-white font-bold text-sm">
            <Activity className="text-cyan-400" size={18} />
            <span>🕸️ Taste Fingerprint Radar Chart</span>
          </div>

          <div className="h-64 w-full flex items-center justify-center">
            <ResponsiveContainer width="100%" height="100%">
              <RadarChart cx="50%" cy="50%" outerRadius="80%" data={radarData}>
                <PolarGrid stroke="#27272a" />
                <PolarAngleAxis dataKey="dimension" stroke="#a1a1aa" tick={{ fontSize: 11, fontWeight: "bold" }} />
                <PolarRadiusAxis angle={30} domain={[0, 100]} stroke="#3f3f46" />
                <Radar name="Taste Fingerprint" dataKey="score" stroke="#10B981" fill="#10B981" fillOpacity={0.3} />
              </RadarChart>
            </ResponsiveContainer>
          </div>

          {/* AI Synthesis Quote */}
          <div className="p-3.5 rounded-xl bg-zinc-900/90 border border-zinc-800 text-xs italic text-cyan-300 font-serif leading-relaxed">
            &quot;{fingerprint?.interpretation || "A harmoniously focused collection centered on cinematic storytelling and rhythm-driven melodies."}&quot;
          </div>
        </div>

        {/* Most "You" Songs (DNA Anchors) & Center of Gravity */}
        <div className="space-y-6">
          <div className="p-6 rounded-2xl glass-card space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-white font-bold text-sm">
                <Music className="text-pink-400" size={18} />
                <span>🎯 Most &quot;You&quot; Songs (DNA Anchors)</span>
              </div>
              <span className="text-[10px] text-zinc-500 font-mono">Centroid Anchors</span>
            </div>

            <div className="space-y-2.5">
              {anchors?.map((anc: any, idx: number) => (
                <div key={anc.track_id} className="p-3 rounded-xl bg-zinc-900/80 border border-zinc-800/80 flex items-center justify-between gap-3 hover:border-emerald-500/40 transition-colors">
                  <div className="flex items-center gap-3">
                    <div className="w-8 h-8 rounded-lg bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center text-emerald-400 font-black text-xs">
                      #{idx + 1}
                    </div>
                    <div>
                      <h4 className="text-xs font-bold text-white">{anc.title}</h4>
                      <p className="text-[10px] text-zinc-400">{anc.artist} • {anc.composer}</p>
                    </div>
                  </div>
                  <span className="px-2.5 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 font-extrabold text-[10px]">
                    {anc.match_score}% Match
                  </span>
                </div>
              ))}
            </div>

            <button
              onClick={() => {
                setSavedDna(true);
                setTimeout(() => setSavedDna(false), 3000);
              }}
              className="w-full py-2.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-xs font-bold text-white flex items-center justify-center gap-2 transition-all cursor-pointer"
            >
              <BookmarkPlus size={14} className="text-emerald-400" />
              <span>{savedDna ? "✓ Saved DNA Playlist!" : "💾 Save My DNA Playlist to Library"}</span>
            </button>
          </div>

          {/* Musical Center of Gravity */}
          <div className="p-6 rounded-2xl glass-card space-y-2">
            <div className="flex items-center gap-2 text-amber-400 font-bold text-xs uppercase tracking-wider">
              <Radio size={16} />
              <span>MUSICAL CENTER OF GRAVITY</span>
            </div>
            <h3 className="text-base font-black text-white">{center_of_gravity?.core_label}</h3>
            <p className="text-xs text-zinc-400">{center_of_gravity?.description}</p>
          </div>
        </div>
      </div>

      {/* 🧠 SECTION 3: DEEP INTELLIGENCE & QUIRKS */}
      <div className="space-y-6">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="p-6 rounded-2xl glass-card space-y-3">
            <div className="flex items-center gap-2 text-amber-400 font-extrabold text-xs uppercase tracking-wider">
              <Flame size={16} />
              <span>TASTE CONTRADICTION</span>
            </div>
            <h3 className="text-base font-extrabold text-white">{contradiction?.headline}</h3>
            <p className="text-xs text-zinc-400 leading-relaxed">{contradiction?.explanation}</p>
          </div>

          <div className="p-6 rounded-2xl glass-card space-y-3">
            <div className="flex items-center gap-2 text-purple-400 font-extrabold text-xs uppercase tracking-wider">
              <Sparkles size={16} />
              <span>HIDDEN SUBCONSCIOUS SIGNATURE</span>
            </div>
            <h3 className="text-base font-extrabold text-purple-300">{hidden_preference?.signature}</h3>
            <p className="text-xs text-zinc-400 leading-relaxed">{hidden_preference?.explanation}</p>
          </div>
        </div>

        {/* Taste Boundary */}
        <div className="p-6 rounded-2xl glass-card space-y-4">
          <div className="flex items-center gap-2 text-white font-extrabold text-xs uppercase tracking-wider">
            <Compass className="text-emerald-400" size={16} />
            <span>🧭 TASTE BOUNDARY (WHERE YOUR TASTE STOPS)</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <div>
              <span className="text-[10px] font-bold text-zinc-500 uppercase block mb-2">YOU THRIVE IN:</span>
              <div className="flex flex-wrap gap-2">
                {boundary?.you_love?.map((item: string) => (
                  <span key={item} className="px-3 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 font-bold text-xs">
                    ✓ {item}
                  </span>
                ))}
              </div>
            </div>

            <div>
              <span className="text-[10px] font-bold text-zinc-500 uppercase block mb-2">BUT RARELY CROSS INTO:</span>
              <div className="flex flex-wrap gap-2">
                {boundary?.rarely_cross?.map((item: string) => (
                  <span key={item} className="px-3 py-1 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 font-bold text-xs">
                    🚫 {item}
                  </span>
                ))}
              </div>
            </div>
          </div>

          <p className="text-xs text-zinc-300 italic bg-zinc-900/60 p-3 rounded-xl border border-zinc-800">
            &quot;{boundary?.verdict}&quot;
          </p>
        </div>

        {/* Surprises Trivia */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {surprises?.map((s: any, idx: number) => (
            <div key={idx} className="p-5 rounded-2xl glass-card space-y-2">
              <h4 className="text-xs font-bold text-white">{s.title}</h4>
              <p className="text-[11px] text-zinc-400 leading-relaxed">{s.body}</p>
            </div>
          ))}
        </div>
      </div>

      {/* 📁 SECTION 4: PLAYLIST DNA COMPARATOR */}
      {playlist_comparison && (
        <div className="p-6 rounded-2xl glass-card space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Layers className="text-cyan-400" size={16} />
              <span>🔬 Playlist vs. Your DNA Drill-Down</span>
            </h3>
            <span className="px-3 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 font-extrabold text-xs">
              {playlist_comparison.comparison?.match_pct}% Match to Your DNA
            </span>
          </div>

          <p className="text-xs text-zinc-400 italic bg-zinc-900/60 p-3 rounded-xl border border-zinc-800">
            &quot;{playlist_comparison.comparison?.summary}&quot;
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {playlist_comparison.comparison?.multipliers?.map((m: any, idx: number) => (
              <div key={idx} className="p-4 rounded-xl bg-zinc-900/80 border border-zinc-800 text-center space-y-1">
                <span className="text-[10px] font-bold uppercase text-zinc-500">{m.dimension}</span>
                <div className="text-2xl font-black text-amber-400">{m.mult}</div>
                <span className="text-[10px] text-zinc-400 font-mono">
                  Playlist: {m.playlist_val} • Library: {m.library_val}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ⌛ SECTION 5: EVOLUTION & TASTE EXPERIMENTS */}
      <div className="space-y-6">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Eras Bar Chart */}
          <div className="p-6 rounded-2xl glass-card space-y-4">
            <div className="flex items-center gap-2 text-white font-bold text-sm">
              <Clock className="text-amber-400" size={18} />
              <span>📜 Taste Evolution Across Eras</span>
            </div>
            <p className="text-xs text-zinc-400 leading-relaxed">{evolution?.trajectory}</p>

            <div className="space-y-3 pt-2 text-xs">
              {Object.entries(evolution?.decades || {}).map(([era, count]: any) => {
                const totalTracksScope = data.total_tracks || scatter_points?.length || 1;
                const pct = Math.min(100, Math.round((count / totalTracksScope) * 100));
                return (
                  <div key={era}>
                    <div className="flex justify-between font-bold text-zinc-300 mb-1 font-mono">
                      <span>{era}</span>
                      <span className="text-emerald-400">{count} songs ({pct}%)</span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-zinc-800 overflow-hidden">
                      <div className="h-full bg-emerald-500 rounded-full" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Long Tail Architecture */}
          <div className="p-6 rounded-2xl glass-card space-y-4">
            <div className="flex items-center gap-2 text-white font-bold text-sm">
              <Layers className="text-purple-400" size={18} />
              <span>👑 The Long-Tail Architecture</span>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div className="p-4 rounded-xl bg-zinc-900/80 border border-zinc-800 text-center">
                <span className="text-[10px] font-bold uppercase text-zinc-500">SUPERSTAR CORE</span>
                <div className="text-2xl font-black text-amber-400 mt-1">{long_tail?.superstar_pct}%</div>
                <span className="text-[10px] text-zinc-500">Held by top 3 artists</span>
              </div>

              <div className="p-4 rounded-xl bg-zinc-900/80 border border-zinc-800 text-center">
                <span className="text-[10px] font-bold uppercase text-zinc-500">THE STRANGERS</span>
                <div className="text-2xl font-black text-purple-400 mt-1">{long_tail?.single_song_c}</div>
                <span className="text-[10px] text-zinc-500">Single-track artists</span>
              </div>
            </div>

            <p className="text-xs text-zinc-400 leading-relaxed bg-zinc-900/50 p-3 rounded-xl border border-zinc-800">
              {long_tail?.summary}
            </p>
          </div>
        </div>

        {/* Actionable Taste Experiments */}
        <div className="space-y-4">
          <h3 className="text-sm font-extrabold text-white flex items-center gap-2">
            <Sparkles className="text-emerald-400" size={16} />
            <span>🧪 Taste Experiments (Actionable Discovery)</span>
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {experiments?.map((exp: any, idx: number) => (
              <div key={idx} className="p-6 rounded-2xl glass-card space-y-3">
                <h4 className="text-xs font-bold text-white">{exp.title}</h4>
                <p className="text-xs text-zinc-400 leading-relaxed">{exp.body}</p>

                <a
                  href="/discover"
                  className="inline-flex items-center gap-2 text-xs font-bold text-emerald-400 hover:text-emerald-300 transition-colors pt-1"
                >
                  <span>🚀 Explore in Discover</span>
                  <span>↗</span>
                </a>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
