"use client";

import React, { useEffect, useState } from "react";
import { fetchApi } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";
import {
  Compass,
  Sparkles,
  Play,
  BookmarkPlus,
  Radio,
  Check,
  RotateCcw,
  Sliders,
  ExternalLink,
  Shuffle,
  Activity,
  User,
} from "lucide-react";

interface FilterOptions {
  composers: string[];
  actors: string[];
  eras: string[];
  moods: string[];
}

export default function DiscoverPage() {
  const { playTrack } = usePlayer();

  // State: Inputs & Options
  const [prompt, setPrompt] = useState("");
  const [selectedRuntime, setSelectedRuntime] = useState<number | null>(30); // default 30 mins
  const [filterData, setFilterData] = useState<FilterOptions>({
    composers: [],
    actors: [],
    eras: [],
    moods: [],
  });

  // Co-Pilot Metadata Filter selections
  const [selComposer, setSelComposer] = useState("All Composers");
  const [selActor, setSelActor] = useState("All Cast");
  const [selEra, setSelEra] = useState("All Eras");
  const [selMood, setSelMood] = useState("All Moods");

  // State: DJ Curation & Session History
  const [aiDjResult, setAiDjResult] = useState<any>(null);
  const [generating, setGenerating] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveTitleInput, setSaveTitleInput] = useState("");
  const [sessionHistory, setSessionHistory] = useState<Array<{ user: string; dj: string }>>([]);
  const [includedTrackIds, setIncludedTrackIds] = useState<Set<number>>(new Set());

  // Fetch filter choices on mount
  useEffect(() => {
    async function loadFilters() {
      try {
        const res = await fetchApi<FilterOptions>("/intelligence/copilot-filters");
        setFilterData({
          composers: res.composers || [],
          actors: res.actors || [],
          eras: res.eras || [],
          moods: res.moods || [],
        });
      } catch (err) {
        console.error("Failed to load co-pilot filters:", err);
      }
    }
    loadFilters();
  }, []);

  // Format track item into full Track interface for PlayerContext
  function formatTrackForPlayer(t: any): Track {
    return {
      track_id: t.track_id,
      clean_title: t.title || t.clean_title || "Unknown Track",
      primary_artist: t.artist || t.primary_artist || "Unknown Artist",
      composer: t.composer || "Maestro",
      genre: t.genre || "Music",
      duration_seconds: t.duration_seconds || 210,
      youtube_video_id: t.youtube_video_id,
      cover_url:
        t.cover_url ||
        (t.youtube_video_id ? `https://img.youtube.com/vi/${t.youtube_video_id}/mqdefault.jpg` : undefined),
    };
  }

  // Run or refine AI DJ Curation
  async function handleRunDj(customPrompt?: string, durMinutes?: number | null) {
    const activePrompt = (customPrompt !== undefined ? customPrompt : prompt).trim();
    const activeDuration = durMinutes !== undefined ? durMinutes : selectedRuntime;
    const hasFilters =
      selComposer !== "All Composers" ||
      selActor !== "All Cast" ||
      selEra !== "All Eras" ||
      selMood !== "All Moods";

    if (!activePrompt && !hasFilters) return;

    setGenerating(true);
    setSaved(false);

    const explicitFiltersPayload = {
      composer: selComposer !== "All Composers" ? selComposer : null,
      actor: selActor !== "All Cast" ? selActor : null,
      era: selEra !== "All Eras" ? selEra : null,
      mood: selMood !== "All Moods" ? selMood : null,
    };

    try {
      const res = await fetchApi<any>("/intelligence/ai-dj", {
        method: "POST",
        body: JSON.stringify({
          prompt: activePrompt || "Curated Studio Playlist",
          target_duration_minutes: activeDuration,
          explicit_filters: explicitFiltersPayload,
        }),
      });

      setAiDjResult(res);
      setSaveTitleInput(res.suggested_title || "Curated Studio Mix");
      setSessionHistory((prev) => [
        ...prev,
        { user: activePrompt || "Metadata Filter Mix", dj: res.dj_intro },
      ]);

      // Initialize all tracks as selected
      if (res.tracks) {
        setIncludedTrackIds(new Set(res.tracks.map((t: any) => t.track_id)));
      }
    } catch (err) {
      console.error("Failed to execute AI DJ curation:", err);
    } finally {
      setGenerating(false);
    }
  }

  // Reset DJ Session
  function handleResetSession() {
    setAiDjResult(null);
    setPrompt("");
    setSessionHistory([]);
    setIncludedTrackIds(new Set());
    setSelComposer("All Composers");
    setSelActor("All Cast");
    setSelEra("All Eras");
    setSelMood("All Moods");
  }

  // Auto-Flow Energy Sort (Warmup -> Peak -> Cooldown)
  function handleAutoFlowSort() {
    if (!aiDjResult || !aiDjResult.tracks) return;
    const sorted = [...aiDjResult.tracks].sort((a, b) => a.energy - b.energy);

    // Build crescendo curve: low -> high -> mid
    const lowMid = sorted.filter((t) => t.energy < 55);
    const peak = sorted.filter((t) => t.energy >= 80);
    const mid = sorted.filter((t) => t.energy >= 55 && t.energy < 80);

    const reordered = [...lowMid, ...peak, ...mid];
    setAiDjResult({ ...aiDjResult, tracks: reordered });
  }

  // Toggle individual track selection
  function toggleTrackSelection(trackId: number) {
    const next = new Set(includedTrackIds);
    if (next.has(trackId)) {
      next.delete(trackId);
    } else {
      next.add(trackId);
    }
    setIncludedTrackIds(next);
  }

  // Save selected tracks to playlist
  async function handleSavePlaylist() {
    if (!aiDjResult || !aiDjResult.tracks || includedTrackIds.size === 0) return;
    try {
      const activeIds = Array.from(includedTrackIds);
      await fetchApi<any>("/intelligence/save-playlist", {
        method: "POST",
        body: JSON.stringify({
          playlist_name: saveTitleInput || aiDjResult.suggested_title || "AI DJ Curated Mix",
          description: aiDjResult.dj_intro || "Custom AI Radio DJ Curation",
          track_ids: activeIds,
        }),
      });
      setSaved(true);
      setTimeout(() => setSaved(false), 4000);
    } catch (err) {
      console.error("Failed to save playlist:", err);
    }
  }

  // Active track items calculation
  const activeTracks = (aiDjResult?.tracks || []).filter((t: any) =>
    includedTrackIds.has(t.track_id)
  );

  const activeDurationSeconds = activeTracks.reduce(
    (acc: number, t: any) => acc + (t.duration_seconds || 210),
    0
  );
  const activeMins = Math.floor(activeDurationSeconds / 60);
  const activeSecs = activeDurationSeconds % 60;
  const activeRuntimeFormatted = `${activeMins}m ${activeSecs < 10 ? "0" : ""}${activeSecs}s`;

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-16">
      {/* Page Title */}
      <div>
        <h1 className="text-2xl font-extrabold text-white tracking-tight flex items-center gap-2">
          <Compass className="text-cyan-400" size={24} />
          <span>AI Radio DJ & Vibe Studio</span>
        </h1>
        <p className="text-xs text-zinc-400 mt-1">
          Conversational playlist curation, runtime budgeting, co-pilot metadata constraints, and visual energy progression.
        </p>
      </div>

      {/* 2-COLUMN SPLIT CONSOLE LAYOUT (40% DJ Control Booth + 60% Studio Canvas) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* ========================================================================= */}
        {/* LEFT PANEL (40%): DJ CONTROL BOOTH */}
        {/* ========================================================================= */}
        <div className="lg:col-span-5 p-5 rounded-3xl bg-zinc-950/90 border border-zinc-800 shadow-2xl space-y-5">
          <div className="flex items-center justify-between border-b border-zinc-800/80 pb-3">
            <div className="flex items-center gap-2">
              <Radio className="text-cyan-400 animate-pulse" size={20} />
              <h2 className="text-sm font-extrabold text-white uppercase tracking-wider">
                DJ Control Booth
              </h2>
            </div>
            <button
              onClick={handleResetSession}
              className="text-[11px] font-bold text-zinc-400 hover:text-rose-400 flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-900 border border-zinc-800 transition-all cursor-pointer"
            >
              <RotateCcw size={12} />
              <span>Reset DJ Session</span>
            </button>
          </div>

          {/* 1. Idea Starters */}
          <div className="space-y-2">
            <span className="text-[10px] font-mono font-bold text-zinc-400 uppercase tracking-wider">
              IDEA STARTERS
            </span>
            <div className="grid grid-cols-2 gap-2 text-xs">
              {[
                { label: "⚡ High Energy Drive", prompt: "High energy workout mix with fast tempo and driving beats", dur: 30 },
                { label: "🌙 Late Night Acoustic", prompt: "Mellow acoustic and peaceful soulful songs for quiet evenings", dur: 30 },
                { label: "🎧 Focus & Deep Work", prompt: "Upbeat rhythmic flow for concentration and deep focus", dur: 45 },
                { label: "⏳ Timeless Classics", prompt: "Timeless nostalgic classics and beloved anthems from my collection", dur: 30 },
              ].map((starter, idx) => (
                <button
                  key={idx}
                  onClick={() => {
                    setPrompt(starter.prompt);
                    setSelectedRuntime(starter.dur);
                    handleRunDj(starter.prompt, starter.dur);
                  }}
                  className="px-3 py-2 rounded-xl bg-zinc-900/90 border border-zinc-800 text-[11px] text-zinc-300 hover:text-cyan-300 hover:border-cyan-500/40 text-left truncate transition-all cursor-pointer"
                >
                  {starter.label}
                </button>
              ))}
            </div>
          </div>

          {/* 2. Conversational Input */}
          <div className="space-y-2">
            <label className="text-[10px] font-mono font-bold text-zinc-400 uppercase tracking-wider block">
              {aiDjResult ? "Talk to the DJ (Refine Active Mix)" : "Describe your Vibe / Prompt"}
            </label>
            <input
              type="text"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleRunDj()}
              placeholder={
                aiDjResult
                  ? "Tell the DJ what to adjust (e.g. 'Add Shah Rukh Khan songs', 'Make it faster')..."
                  : "Describe your playlist vibe or dream mix..."
              }
              className="w-full px-4 py-3 bg-zinc-900 border border-zinc-800 rounded-2xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-cyan-500/60 shadow-inner"
            />
          </div>

          {/* 3. Runtime Budget & Action Button */}
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
            {/* Runtime Pills */}
            <div className="flex-1 flex items-center gap-1.5 bg-zinc-900/80 border border-zinc-800 p-1.5 rounded-2xl overflow-x-auto">
              <span className="text-[9px] font-mono font-bold text-zinc-500 uppercase px-1">Budget:</span>
              {[
                { label: "No Limit", val: null },
                { label: "15m", val: 15 },
                { label: "30m", val: 30 },
                { label: "45m", val: 45 },
                { label: "60m", val: 60 },
              ].map((rt) => (
                <button
                  key={rt.label}
                  onClick={() => {
                    setSelectedRuntime(rt.val);
                    if (aiDjResult) {
                      handleRunDj(prompt, rt.val);
                    }
                  }}
                  className={`px-2.5 py-1 rounded-xl text-[10px] font-mono font-bold transition-all cursor-pointer whitespace-nowrap ${
                    selectedRuntime === rt.val
                      ? "bg-cyan-500 text-black shadow-md"
                      : "text-zinc-400 hover:text-white"
                  }`}
                >
                  {rt.label}
                </button>
              ))}
            </div>

            <button
              onClick={() => handleRunDj()}
              disabled={generating || (!prompt.trim() && selComposer === "All Composers" && selActor === "All Cast" && selEra === "All Eras" && selMood === "All Moods")}
              className="px-5 py-3 rounded-2xl bg-cyan-500 hover:bg-cyan-400 text-black font-bold text-xs flex items-center justify-center gap-2 transition-all shadow-lg cursor-pointer disabled:opacity-50 min-w-[120px]"
            >
              {generating ? (
                <div className="w-4 h-4 border-2 border-black border-t-transparent rounded-full animate-spin" />
              ) : (
                <Sparkles size={15} />
              )}
              <span>{generating ? "Curating..." : aiDjResult ? "Refine Mix 💬" : "Curate Mix 🧠"}</span>
            </button>
          </div>

          {/* 4. Co-Pilot Metadata Constraints */}
          <div className="pt-3 border-t border-zinc-800/80 space-y-3">
            <div className="flex items-center gap-1.5 text-xs font-bold text-zinc-300">
              <Sliders size={14} className="text-cyan-400" />
              <span>Co-Pilot Metadata Constraints</span>
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="text-[10px] font-mono text-zinc-500 block mb-1">Composer</label>
                <select
                  value={selComposer}
                  onChange={(e) => setSelComposer(e.target.value)}
                  className="w-full px-2.5 py-2 rounded-xl bg-zinc-900 border border-zinc-800 text-xs text-zinc-200 focus:outline-none focus:border-cyan-500/50"
                >
                  <option value="All Composers">All Composers</option>
                  {filterData.composers.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-[10px] font-mono text-zinc-500 block mb-1">Star Cast</label>
                <select
                  value={selActor}
                  onChange={(e) => setSelActor(e.target.value)}
                  className="w-full px-2.5 py-2 rounded-xl bg-zinc-900 border border-zinc-800 text-xs text-zinc-200 focus:outline-none focus:border-cyan-500/50"
                >
                  <option value="All Cast">All Cast</option>
                  {filterData.actors.map((a) => (
                    <option key={a} value={a}>{a}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-[10px] font-mono text-zinc-500 block mb-1">Era / Decade</label>
                <select
                  value={selEra}
                  onChange={(e) => setSelEra(e.target.value)}
                  className="w-full px-2.5 py-2 rounded-xl bg-zinc-900 border border-zinc-800 text-xs text-zinc-200 focus:outline-none focus:border-cyan-500/50"
                >
                  <option value="All Eras">All Eras</option>
                  {filterData.eras.map((e) => (
                    <option key={e} value={e}>{e}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-[10px] font-mono text-zinc-500 block mb-1">Mood</label>
                <select
                  value={selMood}
                  onChange={(e) => setSelMood(e.target.value)}
                  className="w-full px-2.5 py-2 rounded-xl bg-zinc-900 border border-zinc-800 text-xs text-zinc-200 focus:outline-none focus:border-cyan-500/50"
                >
                  <option value="All Moods">All Moods</option>
                  {filterData.moods.map((m) => (
                    <option key={m} value={m}>{m}</option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          {/* 5. Session Memory Stream */}
          {sessionHistory.length > 0 && (
            <div className="pt-3 border-t border-zinc-800/80 space-y-2">
              <span className="text-[10px] font-mono font-bold text-zinc-500 uppercase tracking-wider block">
                SESSION MEMORY
              </span>
              <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                {sessionHistory.map((turn, idx) => (
                  <div
                    key={idx}
                    className="p-2.5 rounded-xl bg-zinc-900/60 border border-zinc-800/60 text-[11px] space-y-1"
                  >
                    <div className="flex items-center gap-1.5 text-cyan-400 font-bold">
                      <User size={12} />
                      <span>You:</span>
                      <span className="text-zinc-300 font-normal italic">&quot;{turn.user}&quot;</span>
                    </div>
                    <div className="flex items-start gap-1.5 text-emerald-400 font-bold">
                      <Radio size={12} className="mt-0.5 flex-shrink-0" />
                      <div>
                        <span>DJ:</span>
                        <span className="text-zinc-400 font-normal text-[10px] block line-clamp-2">
                          {turn.dj}
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* ========================================================================= */}
        {/* RIGHT PANEL (60%): LIVE PLAYLIST CANVAS & STUDIO DECK */}
        {/* ========================================================================= */}
        <div className="lg:col-span-7 space-y-5">
          {!aiDjResult || !aiDjResult.tracks || aiDjResult.tracks.length === 0 ? (
            /* Welcoming Studio Canvas Placeholder */
            <div className="p-12 rounded-3xl bg-zinc-950/60 border-2 border-dashed border-zinc-800/80 text-center space-y-4">
              <div className="w-16 h-16 rounded-2xl bg-zinc-900 border border-zinc-800 flex items-center justify-center mx-auto text-cyan-400">
                <Radio size={32} />
              </div>
              <div>
                <h3 className="text-lg font-bold text-white">Your DJ Canvas is Ready</h3>
                <p className="text-xs text-zinc-400 max-w-sm mx-auto mt-1 leading-relaxed">
                  Choose an Idea Starter on the left, pick metadata filters, or type your custom prompt to co-create a studio playlist with AI Radio DJ storytelling.
                </p>
              </div>
            </div>
          ) : (
            /* Active DJ Studio Canvas */
            <div className="space-y-5 animate-in fade-in">
              {/* 1. AI Radio DJ Monologue Hero Card */}
              <div className="p-5 rounded-3xl bg-gradient-to-br from-cyan-950/40 via-zinc-900 to-black border border-cyan-500/30 shadow-2xl space-y-3">
                <div className="flex items-center justify-between flex-wrap gap-2 border-b border-zinc-800/80 pb-3">
                  <div className="flex items-center gap-2">
                    <Radio className="text-cyan-400" size={20} />
                    <h2 className="text-xs font-black text-cyan-300 uppercase tracking-widest">
                      AI Radio DJ Monologue
                    </h2>
                  </div>
                  <div className="px-3 py-1 rounded-full bg-cyan-500/10 border border-cyan-500/30 text-cyan-300 font-mono text-[10px] font-bold">
                    📊 {activeTracks.length} Active Tracks • ⏱ {activeRuntimeFormatted} • Mood: {aiDjResult.dominant_mood || "Soulful Acoustic"}
                  </div>
                </div>

                <div className="p-4 rounded-2xl bg-black/40 border border-cyan-500/20 text-xs italic text-cyan-100 font-serif leading-relaxed">
                  &quot;{aiDjResult.dj_intro}&quot;
                </div>
              </div>

              {/* 2. Visual Energy Progression Arc Chart */}
              <div className="p-5 rounded-3xl bg-zinc-950/90 border border-zinc-800 shadow-xl space-y-3">
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div className="flex items-center gap-2">
                    <Activity className="text-amber-400" size={16} />
                    <h3 className="text-xs font-extrabold text-white uppercase tracking-wider">
                      Visual Energy Progression Arc
                    </h3>
                  </div>
                  <span className="text-[10px] font-mono text-zinc-500">
                    Warmup (Low-Mid) ➔ Peak Adrenaline ➔ Cooldown (Soulful)
                  </span>
                </div>

                {/* Bar Chart Container */}
                <div className="flex items-end gap-2 overflow-x-auto pt-4 pb-2 px-2 border-b border-zinc-800/60 min-h-[90px]">
                  {aiDjResult.tracks.map((t: any, idx: number) => {
                    const energy = t.energy || 50;
                    const heightPx = Math.max(16, Math.round((energy / 100) * 56));
                    const isSelected = includedTrackIds.has(t.track_id);

                    // Energy level styling
                    let bgGradient = "from-blue-500 to-indigo-600";
                    let glowColor = "rgba(59, 130, 246, 0.3)";
                    if (energy >= 80) {
                      bgGradient = "from-emerald-400 to-emerald-600";
                      glowColor = "rgba(16, 185, 129, 0.4)";
                    } else if (energy >= 55) {
                      bgGradient = "from-amber-400 to-amber-600";
                      glowColor = "rgba(245, 158, 11, 0.35)";
                    }

                    return (
                      <div
                        key={t.track_id}
                        onClick={() => toggleTrackSelection(t.track_id)}
                        className={`flex flex-col items-center gap-1 cursor-pointer transition-all ${
                          isSelected ? "opacity-100 scale-100" : "opacity-30 scale-95"
                        }`}
                        title={`#${idx + 1} ${t.title} (${energy}% Energy)`}
                      >
                        <span className="text-[9px] font-mono font-bold text-zinc-500">#{idx + 1}</span>
                        <div className="h-14 flex items-end justify-center w-5">
                          <div
                            style={{ height: `${heightPx}px`, boxShadow: isSelected ? `0 0 10px ${glowColor}` : "none" }}
                            className={`w-3.5 rounded-t-md bg-gradient-to-t ${bgGradient} transition-all`}
                          />
                        </div>
                        <span className="text-[9px] font-mono font-black text-zinc-300">{energy}%</span>
                      </div>
                    );
                  })}
                </div>

                {/* Auto-Flow Energy Sort Button */}
                <div className="flex justify-end pt-1">
                  <button
                    onClick={handleAutoFlowSort}
                    className="px-3.5 py-1.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-[11px] font-bold text-amber-400 hover:text-amber-300 flex items-center gap-1.5 transition-all cursor-pointer"
                  >
                    <Shuffle size={13} />
                    <span>Auto-Flow Energy Sort</span>
                  </button>
                </div>
              </div>

              {/* 3. Action & Save Playlist Bar */}
              <div className="p-4 rounded-3xl glass-card flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      const formatted = activeTracks.map((t: any) => formatTrackForPlayer(t));
                      if (formatted.length > 0) playTrack(formatted[0], formatted);
                    }}
                    disabled={activeTracks.length === 0}
                    className="px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center gap-2 shadow-lg cursor-pointer disabled:opacity-50"
                  >
                    <Play size={15} fill="black" />
                    <span>▶ Play DJ Mix ({activeTracks.length})</span>
                  </button>
                </div>

                <div className="flex items-center gap-2 flex-1 sm:max-w-md">
                  <input
                    type="text"
                    value={saveTitleInput}
                    onChange={(e) => setSaveTitleInput(e.target.value)}
                    placeholder="Playlist Title..."
                    className="flex-1 px-3.5 py-2 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white focus:outline-none focus:border-cyan-500/50"
                  />
                  <button
                    onClick={handleSavePlaylist}
                    disabled={includedTrackIds.size === 0}
                    className="px-4 py-2 rounded-xl bg-rose-500 hover:bg-rose-400 text-white text-xs font-bold flex items-center gap-1.5 transition-all cursor-pointer disabled:opacity-50 whitespace-nowrap"
                  >
                    {saved ? <Check size={15} /> : <BookmarkPlus size={15} />}
                    <span>{saved ? "Saved!" : "💾 Save to Playlists"}</span>
                  </button>
                </div>
              </div>

              {/* 4. Curated Tracks List with Include Checkboxes & YouTube Links */}
              <div className="space-y-3">
                <div className="flex items-center justify-between px-1">
                  <h3 className="text-xs font-extrabold text-white uppercase tracking-wider">
                    Curated Tracks ({includedTrackIds.size} of {aiDjResult.tracks.length} Selected)
                  </h3>
                  <button
                    onClick={() => {
                      if (includedTrackIds.size === aiDjResult.tracks.length) {
                        setIncludedTrackIds(new Set());
                      } else {
                        setIncludedTrackIds(new Set(aiDjResult.tracks.map((t: any) => t.track_id)));
                      }
                    }}
                    className="text-[10px] font-bold text-cyan-400 hover:underline cursor-pointer"
                  >
                    {includedTrackIds.size === aiDjResult.tracks.length ? "Deselect All" : "Select All"}
                  </button>
                </div>

                <div className="space-y-2.5 max-h-[calc(100vh-260px)] overflow-y-auto pr-1">
                  {aiDjResult.tracks.map((t: any, idx: number) => {
                    const isSelected = includedTrackIds.has(t.track_id);

                    return (
                      <div
                        key={t.track_id}
                        className={`p-3.5 rounded-2xl bg-zinc-900/80 border transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
                          isSelected
                            ? "border-zinc-800/90 hover:border-cyan-500/40"
                            : "border-zinc-900 opacity-50"
                        }`}
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          {/* Checkbox */}
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onChange={() => toggleTrackSelection(t.track_id)}
                            className="w-4 h-4 rounded accent-rose-500 cursor-pointer flex-shrink-0"
                          />

                          {/* Cover Thumbnail */}
                          <div className="w-11 h-11 rounded-xl bg-zinc-800 overflow-hidden flex-shrink-0 relative border border-zinc-800">
                            {t.cover_url ? (
                              <img src={t.cover_url} alt="" className="w-full h-full object-cover" />
                            ) : (
                              <div className="w-full h-full flex items-center justify-center font-bold text-zinc-600">
                                🎵
                              </div>
                            )}
                          </div>

                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-[10px] font-mono text-zinc-500 font-bold">
                                #{idx + 1}
                              </span>
                              <h4 className="font-bold text-xs text-white truncate">{t.title}</h4>
                              <span className="px-2 py-0.5 rounded bg-zinc-800 text-zinc-400 font-mono text-[9px]">
                                ⚡ {t.energy}% Energy
                              </span>
                            </div>
                            <p className="text-[11px] text-zinc-400 truncate mt-0.5">
                              {t.artist} • {t.composer}
                            </p>
                            <p className="text-[10px] text-cyan-300/90 italic mt-0.5 truncate">
                              💬 {t.anecdote}
                            </p>
                          </div>
                        </div>

                        {/* Actions */}
                        <div className="flex items-center gap-2 self-end sm:self-center flex-shrink-0">
                          {t.youtube_video_id && (
                            <a
                              href={`https://www.youtube.com/watch?v=${t.youtube_video_id}`}
                              target="_blank"
                              rel="noreferrer"
                              className="px-2.5 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-[10px] font-bold flex items-center gap-1 transition-all"
                            >
                              <span>▶ YouTube</span>
                              <ExternalLink size={10} />
                            </a>
                          )}

                          <button
                            onClick={() => {
                              const formattedQueue = activeTracks.map((item: any) => formatTrackForPlayer(item));
                              const targetTrack = formatTrackForPlayer(t);
                              playTrack(targetTrack, formattedQueue);
                            }}
                            className="p-2 rounded-xl bg-zinc-800 hover:bg-cyan-500 hover:text-black text-white transition-all cursor-pointer"
                          >
                            <Play size={14} fill="currentColor" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
