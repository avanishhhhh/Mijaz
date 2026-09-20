"use client";

import React, { useEffect, useState, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { fetchApi } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";
import {
  Search,
  Play,
  Trash2,
  ExternalLink,
  Music,
  Edit3,
  Sparkles,
  Check,
  X,
  Radio,
  Zap,
  Sliders,
  RotateCcw,
} from "lucide-react";

function SongsContent() {
  const searchParams = useSearchParams();
  const searchParam = searchParams.get("search") || "";
  const genreParam = searchParams.get("genre") || "";
  const artistParam = searchParams.get("artist") || "";
  const moodParam = searchParams.get("mood") || "";

  const { playTrack } = usePlayer();
  const [tracks, setTracks] = useState<Track[]>([]);
  const [filteredTracks, setFilteredTracks] = useState<Track[]>([]);
  const [activeTrack, setActiveTrack] = useState<Track | null>(null);
  
  const [search, setSearch] = useState(searchParam);
  const [selectedGenre, setSelectedGenre] = useState(genreParam);
  const [selectedArtist, setSelectedArtist] = useState(artistParam);
  const [selectedMood, setSelectedMood] = useState(moodParam);
  const [activeCategory, setActiveCategory] = useState("all");
  const [loading, setLoading] = useState(true);

  // Sync filter states when URL searchParams update
  useEffect(() => {
    setSearch(searchParams.get("search") || "");
    setSelectedGenre(searchParams.get("genre") || "");
    setSelectedArtist(searchParams.get("artist") || "");
    setSelectedMood(searchParams.get("mood") || "");
  }, [searchParams]);

  // Edit Metadata State
  const [isEditing, setIsEditing] = useState(false);
  const [editForm, setEditForm] = useState<any>({});

  // Research Metadata State
  const [researching, setResearching] = useState(false);
  const [researchResult, setResearchResult] = useState<any>(null);

  // Delete Confirmation State
  const [isDeleting, setIsDeleting] = useState(false);

  // Fetch all tracks from library
  useEffect(() => {
    async function loadTracks() {
      setLoading(true);
      try {
        const res = await fetchApi<any>("/library/tracks");
        const loadedTracks: Track[] = res.tracks || [];
        setTracks(loadedTracks);
        if (loadedTracks.length > 0) {
          setActiveTrack(loadedTracks[0]);
        }
      } catch (err) {
        console.error("Failed to load tracks:", err);
      } finally {
        setLoading(false);
      }
    }
    loadTracks();
  }, []);

  // Filter tracks based on genre, artist, search bar & preset pills
  useEffect(() => {
    let result = [...tracks];

    // Dedicated Genre Filter
    if (selectedGenre.trim()) {
      const g = selectedGenre.toLowerCase().trim();
      result = result.filter(
        (t) => t.genre && (t.genre.toLowerCase().trim() === g || t.genre.toLowerCase().trim().includes(g))
      );
    }

    // Dedicated Artist Filter
    if (selectedArtist.trim()) {
      const a = selectedArtist.toLowerCase().trim();
      result = result.filter(
        (t) =>
          (t.primary_artist && t.primary_artist.toLowerCase().includes(a)) ||
          (t.composer && t.composer.toLowerCase().includes(a))
      );
    }

    // Dedicated Mood Filter
    if (selectedMood.trim()) {
      const m = selectedMood.toLowerCase().trim();
      result = result.filter(
        (t) => t.moods && t.moods.some((mood) => mood.toLowerCase().includes(m))
      );
    }

    // Category preset filters
    if (activeCategory === "soundtracks") {
      result = result.filter((t) => (t.genre && t.genre.toLowerCase().includes("soundtrack")) || t.album_movie);
    } else if (activeCategory === "energy") {
      result = result.filter((t) => (t.bpm && t.bpm > 120) || (t.moods && t.moods.some((m) => m.toLowerCase().includes("energetic") || m.toLowerCase().includes("party"))));
    } else if (activeCategory === "romantic") {
      result = result.filter((t) => t.moods && t.moods.some((m) => m.toLowerCase().includes("romantic") || m.toLowerCase().includes("soulful") || m.toLowerCase().includes("sad")));
    } else if (activeCategory === "90s") {
      result = result.filter((t) => (t.release_year && t.release_year >= 1990 && t.release_year <= 1999) || (t.era_decade && t.era_decade.includes("1990")));
    } else if (activeCategory === "lofi") {
      result = result.filter((t) => t.clean_title.toLowerCase().includes("remix") || t.clean_title.toLowerCase().includes("lofi"));
    }

    // Search text filtering
    if (search.trim()) {
      const q = search.toLowerCase().trim();
      result = result.filter(
        (t) =>
          (t.clean_title && t.clean_title.toLowerCase().includes(q)) ||
          (t.primary_artist && t.primary_artist.toLowerCase().includes(q)) ||
          (t.composer && t.composer.toLowerCase().includes(q)) ||
          (t.album_movie && t.album_movie.toLowerCase().includes(q)) ||
          (t.genre && t.genre.toLowerCase().includes(q)) ||
          (t.moods && t.moods.some((m) => m.toLowerCase().includes(q)))
      );
    }

    setFilteredTracks(result);
    if (result.length > 0 && (!activeTrack || !result.some((t) => t.track_id === activeTrack.track_id))) {
      setActiveTrack(result[0]);
    }
  }, [tracks, search, selectedGenre, selectedArtist, selectedMood, activeCategory]);

  // Open Edit Metadata mode
  function handleOpenEdit() {
    if (!activeTrack) return;
    setEditForm({
      clean_title: activeTrack.clean_title || "",
      primary_artist: activeTrack.primary_artist || "",
      composer: activeTrack.composer || "",
      lyricist: activeTrack.lyricist || "",
      album_movie: activeTrack.album_movie || "",
      language: activeTrack.language || "",
      genre: activeTrack.genre || "",
      release_year: activeTrack.release_year || "",
      actors_featured: (activeTrack as any).actors_featured?.join(", ") || "",
      moods: activeTrack.moods?.join(", ") || "",
    });
    setIsEditing(true);
  }

  // Save Metadata changes to backend SQLite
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

  // Research Metadata via AI & MusicBrainz API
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

  // Delete Track
  async function handleDeleteTrack() {
    if (!activeTrack) return;
    try {
      await fetchApi<any>(`/library/tracks/${activeTrack.track_id}`, {
        method: "DELETE",
      });
      const remaining = tracks.filter((t) => t.track_id !== activeTrack.track_id);
      setTracks(remaining);
      setActiveTrack(remaining.length > 0 ? remaining[0] : null);
      setIsDeleting(false);
    } catch (err) {
      console.error("Failed to delete track:", err);
    }
  }

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-16">
      {/* Header Title */}
      <div>
        <h1 className="text-2xl font-extrabold text-white tracking-tight flex items-center gap-2">
          <span>All Songs Studio</span>
        </h1>
        <p className="text-xs text-zinc-400 mt-1">
          Audio Studio &amp; Vinyl Lounge • {tracks.length} tracks with rich cultural DNA
        </p>
      </div>

      {/* SEARCH BAR & CATEGORY PRESET PILLS */}
      <div className="space-y-3">
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-500" size={16} />
            <input
              type="text"
              placeholder="Search song, singer, movie, composer, actor, mood..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-10 pr-4 py-2.5 bg-zinc-900 border border-zinc-800 rounded-2xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-cyan-500/50 shadow-inner"
            />
          </div>
          {search && (
            <button
              onClick={() => setSearch("")}
              className="px-4 py-2 rounded-2xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-xs font-bold text-zinc-400 hover:text-white cursor-pointer"
            >
              Reset
            </button>
          )}
        </div>

        {/* Category Pills */}
        <div className="flex flex-wrap gap-2 text-xs">
          {[
            { id: "all", label: "All" },
            { id: "soundtracks", label: "📻 Soundtracks" },
            { id: "energy", label: "⚡ High Energy" },
            { id: "romantic", label: "🌙 Soulful & Romantic" },
            { id: "90s", label: "📼 90s Hits" },
            { id: "lofi", label: "🎧 Lofi & Remixes" },
          ].map((cat) => (
            <button
              key={cat.id}
              onClick={() => setActiveCategory(cat.id)}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition-all cursor-pointer ${
                activeCategory === cat.id
                  ? "bg-rose-500 text-white shadow-md"
                  : "bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white"
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>

        {/* Active Filter Badges */}
        {(selectedGenre || selectedArtist || selectedMood) && (
          <div className="flex flex-wrap items-center gap-2 pt-1 animate-in fade-in duration-200">
            <span className="text-[11px] font-semibold text-zinc-500 uppercase tracking-wider">Filtered by:</span>
            {selectedGenre && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/10 border border-emerald-500/30 rounded-full text-xs font-semibold text-emerald-400">
                <span>Genre: {selectedGenre}</span>
                <button
                  onClick={() => setSelectedGenre("")}
                  className="hover:text-white transition-colors cursor-pointer"
                  title="Remove genre filter"
                >
                  <X size={12} />
                </button>
              </span>
            )}
            {selectedArtist && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 bg-cyan-500/10 border border-cyan-500/30 rounded-full text-xs font-semibold text-cyan-400">
                <span>Artist: {selectedArtist}</span>
                <button
                  onClick={() => setSelectedArtist("")}
                  className="hover:text-white transition-colors cursor-pointer"
                  title="Remove artist filter"
                >
                  <X size={12} />
                </button>
              </span>
            )}
            {selectedMood && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 bg-purple-500/10 border border-purple-500/30 rounded-full text-xs font-semibold text-purple-400">
                <span>Mood: {selectedMood}</span>
                <button
                  onClick={() => setSelectedMood("")}
                  className="hover:text-white transition-colors cursor-pointer"
                  title="Remove mood filter"
                >
                  <X size={12} />
                </button>
              </span>
            )}
            <button
              onClick={() => {
                setSelectedGenre("");
                setSelectedArtist("");
                setSelectedMood("");
                setSearch("");
                setActiveCategory("all");
              }}
              className="text-[11px] font-semibold text-zinc-400 hover:text-white underline cursor-pointer ml-1"
            >
              Clear filter
            </button>
          </div>
        )}
      </div>

      {/* MASTER-DETAIL 2-COLUMN SPLIT LAYOUT */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* ========================================================================= */}
        {/* LEFT COLUMN (50%): SONG CARDS LIST STREAM */}
        {/* ========================================================================= */}
        <div className="lg:col-span-6 space-y-3 sticky top-6">
          <div className="text-xs font-mono font-bold text-zinc-400 px-1 flex items-center justify-between">
            <span>Displaying {filteredTracks.length} matching songs</span>
            <span className="text-[10px] text-emerald-400 font-medium">⚡ Scroll list to view all {filteredTracks.length} tracks</span>
          </div>

          {loading ? (
            <div className="p-12 text-center text-zinc-500 text-xs glass-card">Loading vault...</div>
          ) : filteredTracks.length === 0 ? (
            <div className="p-12 text-center text-zinc-500 text-xs glass-card">No matching songs found.</div>
          ) : (
            <div className="space-y-2.5 overflow-y-auto pr-1.5 max-h-[calc(100vh-210px)]">
              {filteredTracks.map((t, idx) => {
                const isActive = activeTrack?.track_id === t.track_id;
                const coverUrl =
                  t.cover_url ||
                  (t.youtube_video_id ? `https://img.youtube.com/vi/${t.youtube_video_id}/mqdefault.jpg` : null);

                return (
                  <div
                    key={t.track_id}
                    onClick={() => setActiveTrack(t)}
                    onDoubleClick={() => playTrack(t, filteredTracks)}
                    className={`p-3 rounded-2xl border transition-all flex items-center justify-between gap-3 cursor-pointer select-none ${
                      isActive
                        ? "bg-zinc-900/90 border-emerald-500 shadow-[0_0_15px_rgba(16,185,129,0.2)]"
                        : "bg-zinc-950/60 border-zinc-800/80 hover:border-zinc-700"
                    }`}
                    title="Single click to view details • Double click to play"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      {/* Cover Thumbnail */}
                      <div className="w-12 h-12 rounded-xl bg-zinc-900 border border-zinc-800 overflow-hidden flex-shrink-0 relative">
                        {coverUrl ? (
                          <img src={coverUrl} alt="" className="w-full h-full object-cover" />
                        ) : (
                          <div className="w-full h-full flex items-center justify-center font-bold text-zinc-600">🎵</div>
                        )}
                      </div>

                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-[10px] font-mono text-zinc-500 font-bold">#{idx + 1}</span>
                          <h4 className={`font-bold text-xs truncate ${isActive ? "text-emerald-400" : "text-white"}`}>
                            {t.clean_title}
                          </h4>
                        </div>
                        <p className="text-[11px] text-zinc-400 truncate mt-0.5">
                          {t.album_movie ? `${t.album_movie} ` : ""}{t.release_year ? `(${t.release_year})` : ""} • 🎤 {t.primary_artist || "Unknown Artist"}
                        </p>
                        <p className="text-[10px] text-zinc-500 font-mono mt-0.5 truncate">
                          {t.composer ? `🎼 ${t.composer} • ` : ""}⏱ {t.duration_seconds ? `${Math.floor(t.duration_seconds / 60)}:${(t.duration_seconds % 60).toString().padStart(2, '0')}` : "03:15"}{t.language ? ` • 🌐 ${t.language}` : ""}
                        </p>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* ========================================================================= */}
        {/* RIGHT COLUMN (50%): MASTER DETAIL CARD & METADATA TOOLS */}
        {/* ========================================================================= */}
        <div className="lg:col-span-6 space-y-4 sticky top-6 max-h-[calc(100vh-100px)] overflow-y-auto pr-1">
          {activeTrack ? (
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
                {/* Vinyl Master Overlay Badges */}
                <div className="absolute top-4 left-4 px-3 py-1 rounded-full bg-black/60 backdrop-blur-md border border-white/10 text-[10px] font-mono font-bold text-emerald-400 uppercase tracking-widest">
                  STUDIO MASTER • LOSSLESS
                </div>
                <div className="absolute bottom-4 right-4 px-3 py-1 rounded-full bg-black/60 backdrop-blur-md border border-white/10 text-[10px] font-mono font-bold text-zinc-300">
                  ⏱ {activeTrack.duration_seconds ? `${Math.floor(activeTrack.duration_seconds / 60)}:${(activeTrack.duration_seconds % 60).toString().padStart(2, '0')}` : "03:15"}
                </div>
              </div>

              {/* Title & Metadata Hero Subtitle */}
              <div>
                <h2 className="text-2xl font-black text-white">{activeTrack.clean_title}</h2>
                <p className="text-xs font-mono text-zinc-400 mt-1">
                  {activeTrack.album_movie || "Single / Non-Film"} {activeTrack.release_year ? `(${activeTrack.release_year})` : "• Year N/A"} • 🌐 {activeTrack.language || "Language N/A"} • {activeTrack.genre || "Genre N/A"}
                </p>
              </div>

              {/* Primary Actions: Play & YouTube */}
              <div className="flex items-center gap-3">
                <button
                  onClick={() => playTrack(activeTrack, filteredTracks)}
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
                  <p className={`font-bold mt-1 ${activeTrack.album_movie ? "text-white" : "text-zinc-500 italic"}`}>
                    {activeTrack.album_movie || "Not Found"}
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
                <p className="font-bold text-white">🎵 In Playlists: <span className="text-amber-400">Old Fav, Romantic Lounge</span></p>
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
                    <button onClick={() => setResearchResult(null)} className="text-zinc-400 hover:text-white">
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

              {/* EDIT METADATA MODAL / FORM */}
              {isEditing && (
                <div className="p-4 rounded-2xl bg-zinc-900 border border-cyan-500/40 space-y-3 animate-in fade-in text-xs">
                  <div className="flex items-center justify-between border-b border-zinc-800 pb-2">
                    <span className="font-bold text-cyan-300">Edit Metadata Fields</span>
                    <button onClick={() => setIsEditing(false)} className="text-zinc-400 hover:text-white">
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
                      <label className="text-[10px] text-zinc-500 block mb-1">Film / Album</label>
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
                    <div className="col-span-2">
                      <label className="text-[10px] text-zinc-500 block mb-1">Star Cast (comma separated)</label>
                      <input
                        type="text"
                        value={editForm.actors_featured}
                        onChange={(e) => setEditForm({ ...editForm, actors_featured: e.target.value })}
                        className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                      />
                    </div>
                    <div className="col-span-2">
                      <label className="text-[10px] text-zinc-500 block mb-1">Moods &amp; Atmosphere (comma separated)</label>
                      <input
                        type="text"
                        value={editForm.moods}
                        onChange={(e) => setEditForm({ ...editForm, moods: e.target.value })}
                        className="w-full px-2.5 py-1.5 bg-black border border-zinc-800 rounded-lg text-white text-xs"
                      />
                    </div>
                  </div>

                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      onClick={() => setIsEditing(false)}
                      className="px-3 py-1.5 rounded-lg bg-zinc-800 text-zinc-300 text-xs font-bold"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={handleSaveEdit}
                      className="px-4 py-1.5 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-black text-xs font-bold cursor-pointer"
                    >
                      Save Changes
                    </button>
                  </div>
                </div>
              )}

              {/* MANAGE / DELETE SONG */}
              <div className="p-4 rounded-2xl bg-zinc-900/60 border border-zinc-800 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-zinc-400">⚙️ Manage Song</span>
                  {!isDeleting && (
                    <button
                      onClick={() => setIsDeleting(true)}
                      className="text-rose-400 hover:underline font-bold text-[11px] cursor-pointer"
                    >
                      Delete Track
                    </button>
                  )}
                </div>

                {isDeleting && (
                  <div className="p-3 rounded-xl bg-rose-950/40 border border-rose-500/40 space-y-2">
                    <p className="text-zinc-300">Delete &quot;{activeTrack.clean_title}&quot; from library and all playlists?</p>
                    <div className="flex justify-end gap-2">
                      <button onClick={() => setIsDeleting(false)} className="px-3 py-1 rounded bg-zinc-800 text-zinc-300 text-xs">
                        Cancel
                      </button>
                      <button onClick={handleDeleteTrack} className="px-3 py-1 rounded bg-rose-500 text-white font-bold text-xs">
                        Confirm Delete
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="p-12 text-center text-zinc-500 text-xs glass-card">Select a song to view vinyl studio detail</div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function AllSongsPage() {
  return (
    <Suspense fallback={<div className="p-12 text-center text-zinc-500 text-xs">Loading vault...</div>}>
      <SongsContent />
    </Suspense>
  );
}
