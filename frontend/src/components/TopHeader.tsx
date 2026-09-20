"use client";

import React, { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Search, Home, Settings, Play, X, Music, User, ArrowRight, Loader2 } from "lucide-react";
import { fetchApi } from "@/lib/api";
import { usePlayer, Track } from "@/context/PlayerContext";

export default function TopHeader() {
  const router = useRouter();
  const { playTrack } = usePlayer();

  const [searchQuery, setSearchQuery] = useState("");
  const [results, setResults] = useState<Track[]>([]);
  const [artists, setArtists] = useState<string[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isOpen, setIsOpen] = useState(false);

  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Debounced search query fetching
  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setResults([]);
      setArtists([]);
      setIsLoading(false);
      return;
    }

    setIsLoading(true);
    const timer = setTimeout(async () => {
      try {
        const res = await fetchApi<any>(`/library/tracks?search=${encodeURIComponent(trimmed)}&limit=6`);
        const tracks: Track[] = res.tracks || [];
        setResults(tracks);

        // Extract unique artists from results or query match
        const uniqueArtists = Array.from(
          new Set(
            tracks
              .map((t) => t.primary_artist)
              .filter((a): a is string => Boolean(a && a.trim()))
          )
        ).slice(0, 3);
        setArtists(uniqueArtists);
      } catch (err) {
        console.error("Failed to search tracks:", err);
        setResults([]);
        setArtists([]);
      } finally {
        setIsLoading(false);
      }
    }, 180);

    return () => clearTimeout(timer);
  }, [searchQuery]);

  // Close dropdown on click outside
  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    setIsOpen(false);
    inputRef.current?.blur();
    router.push(`/library/songs?search=${encodeURIComponent(searchQuery.trim())}`);
  };

  const handleSelectTrack = (track: Track) => {
    playTrack(track, results.length > 0 ? results : [track]);
    setIsOpen(false);
  };

  const handleSelectArtist = (artistName: string) => {
    setSearchQuery(artistName);
    setIsOpen(false);
    router.push(`/library/songs?search=${encodeURIComponent(artistName)}`);
  };

  const handleClear = () => {
    setSearchQuery("");
    setResults([]);
    setArtists([]);
    setIsOpen(false);
    inputRef.current?.focus();
  };

  return (
    <header className="sticky top-0 z-40 h-16 bg-[#000000]/90 backdrop-blur-md border-b border-zinc-800/80 px-6 flex items-center justify-between">
      {/* Left: Brand Hero */}
      <div className="flex items-center gap-4">
        <Link href="/" className="flex items-center gap-3 group">
          <div className="w-10 h-10 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center text-xl shadow-[0_0_15px_rgba(16,185,129,0.2)] group-hover:scale-105 transition-transform">
            🪕
          </div>
          <div>
            <span className="font-extrabold text-xl tracking-tight text-white group-hover:text-emerald-400 transition-colors">
              Mizaaj
            </span>
            <span className="text-[10px] block font-semibold text-zinc-400">
              मिज़ाज • Audio & Taste AI
            </span>
          </div>
        </Link>

        <Link
          href="/"
          className="ml-2 w-9 h-9 rounded-full bg-zinc-900 border border-zinc-800 flex items-center justify-center text-zinc-400 hover:text-white hover:border-zinc-700 transition-all"
          title="Home"
        >
          <Home size={18} />
        </Link>
      </div>

      {/* Center: Global Search Input & Dropdown */}
      <div ref={containerRef} className="flex-1 max-w-xl mx-8 relative">
        <form onSubmit={handleSearchSubmit} className="relative">
          <button
            type="submit"
            className="absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-emerald-400 transition-colors"
            title="Search"
          >
            {isLoading ? (
              <Loader2 size={18} className="animate-spin text-emerald-400" />
            ) : (
              <Search size={18} />
            )}
          </button>
          
          <input
            ref={inputRef}
            type="text"
            placeholder="What do you want to play? (Search songs, artists, moods)..."
            value={searchQuery}
            onFocus={() => {
              if (searchQuery.trim()) setIsOpen(true);
            }}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setIsOpen(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                setIsOpen(false);
              }
            }}
            className="w-full h-10 pl-10 pr-10 bg-zinc-900/90 border border-zinc-800 rounded-full text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/50 transition-all shadow-inner"
          />

          {searchQuery && (
            <button
              type="button"
              onClick={handleClear}
              className="absolute right-3.5 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-200 transition-colors"
              title="Clear search"
            >
              <X size={16} />
            </button>
          )}
        </form>

        {/* Live Search Results Dropdown */}
        {isOpen && searchQuery.trim().length > 0 && (
          <div className="absolute left-0 right-0 top-12 mt-1 bg-zinc-950/95 backdrop-blur-xl border border-zinc-800/90 rounded-2xl shadow-2xl overflow-hidden z-50 animate-in fade-in slide-in-from-top-2 duration-150">
            {/* Artists Matches Pills */}
            {artists.length > 0 && (
              <div className="p-3 border-b border-zinc-800/60 bg-zinc-900/40">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400 block mb-2 px-1">
                  Artists
                </span>
                <div className="flex flex-wrap gap-2">
                  {artists.map((artist, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => handleSelectArtist(artist)}
                      className="flex items-center gap-1.5 px-3 py-1 bg-zinc-800 hover:bg-emerald-950 hover:border-emerald-500/40 border border-zinc-700/60 rounded-full text-xs font-medium text-zinc-200 hover:text-emerald-300 transition-all cursor-pointer"
                    >
                      <User size={12} className="text-emerald-400" />
                      <span>{artist}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Songs Results */}
            <div className="p-2 max-h-80 overflow-y-auto divide-y divide-zinc-900">
              {results.length > 0 ? (
                <div>
                  <div className="flex items-center justify-between px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                    <span>Songs</span>
                    <span className="text-zinc-400 font-normal">Click to play</span>
                  </div>
                  {results.map((track) => (
                    <div
                      key={track.track_id}
                      onClick={() => handleSelectTrack(track)}
                      className="group flex items-center justify-between p-2.5 rounded-xl hover:bg-zinc-800/70 transition-all cursor-pointer"
                    >
                      <div className="flex items-center gap-3 min-w-0 pr-2">
                        <div className="w-10 h-10 rounded-lg bg-zinc-900 border border-zinc-800 flex items-center justify-center shrink-0 overflow-hidden relative group-hover:border-emerald-500/30">
                          {track.cover_url ? (
                            <img
                              src={track.cover_url}
                              alt={track.clean_title}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            <Music size={16} className="text-zinc-500 group-hover:text-emerald-400" />
                          )}
                          <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                            <Play size={14} className="text-white fill-current" />
                          </div>
                        </div>

                        <div className="min-w-0">
                          <p className="text-sm font-semibold text-zinc-100 truncate group-hover:text-emerald-400 transition-colors">
                            {track.clean_title}
                          </p>
                          <p className="text-xs text-zinc-400 truncate">
                            {track.primary_artist || "Unknown Artist"}
                            {track.album_movie ? ` • ${track.album_movie}` : ""}
                            {track.release_year ? ` (${track.release_year})` : ""}
                          </p>
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleSelectTrack(track);
                        }}
                        className="w-8 h-8 rounded-full bg-zinc-800 group-hover:bg-emerald-500 text-zinc-300 group-hover:text-black flex items-center justify-center shrink-0 transition-all shadow-sm"
                        title="Play track"
                      >
                        <Play size={14} className="fill-current ml-0.5" />
                      </button>
                    </div>
                  ))}
                </div>
              ) : !isLoading ? (
                <div className="py-6 px-4 text-center">
                  <p className="text-sm text-zinc-300 font-medium">
                    No exact songs found for &quot;{searchQuery}&quot;
                  </p>
                  <p className="text-xs text-zinc-400 mt-1">
                    Press <span className="font-semibold text-emerald-400">Enter</span> to search the entire library or import new songs.
                  </p>
                </div>
              ) : null}
            </div>

            {/* Bottom Footer Action */}
            <div className="p-2.5 bg-zinc-900/80 border-t border-zinc-800/80 flex items-center justify-between">
              <button
                type="button"
                onClick={handleSearchSubmit}
                className="w-full flex items-center justify-center gap-2 py-2 px-4 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 text-xs font-semibold hover:border-emerald-500/50 transition-all cursor-pointer"
              >
                <span>View all library results for &quot;{searchQuery}&quot;</span>
                <ArrowRight size={14} />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Right: Top-Right Admin & Settings Link */}
      <div>
        <Link
          href="/admin"
          className="flex items-center gap-2 px-4 py-2 rounded-full bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 hover:border-zinc-700 text-sm font-semibold text-zinc-300 hover:text-white transition-all cursor-pointer"
        >
          <Settings size={18} className="text-emerald-400" />
          <span>Admin & Settings</span>
        </Link>
      </div>
    </header>
  );
}
