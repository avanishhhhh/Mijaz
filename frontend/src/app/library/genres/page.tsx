"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { fetchApi } from "@/lib/api";
import { usePlayer } from "@/context/PlayerContext";
import { Disc, Music, Play, ArrowRight } from "lucide-react";

export default function GenresPage() {
  const { playTrack } = usePlayer();
  const [genres, setGenres] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function loadGenres() {
      try {
        const res = await fetchApi<any>("/library/genres");
        setGenres(res.genres || []);
      } catch (err) {
        console.error("Failed to load genres:", err);
      } finally {
        setLoading(false);
      }
    }
    loadGenres();
  }, []);

  async function handlePlayGenre(genreName: string) {
    try {
      const res = await fetchApi<any>(`/library/tracks?genre=${encodeURIComponent(genreName)}&limit=100`);
      if (res.tracks && res.tracks.length > 0) {
        playTrack(res.tracks[0], res.tracks);
      }
    } catch (err) {
      console.error("Failed to play genre mix:", err);
    }
  }

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div>
        <h1 className="text-2xl font-extrabold text-white tracking-tight">Genres & Traditions Studio</h1>
        <p className="text-xs text-zinc-400 mt-1">Automatic 12-Major Genre classification breakdown across your library.</p>
      </div>

      {loading ? (
        <div className="p-12 text-center text-zinc-500 text-xs">Loading genres...</div>
      ) : genres.length === 0 ? (
        <div className="p-12 glass-card text-center text-zinc-500 text-xs">No genre tags found.</div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-5">
          {genres.map((g, idx) => (
            <div key={idx} className="p-5 rounded-2xl glass-card space-y-4 group hover:-translate-y-1 transition-all flex flex-col justify-between">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="w-10 h-10 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 flex items-center justify-center font-bold">
                    <Disc size={20} />
                  </div>
                  <span className="text-xs font-mono font-bold text-emerald-400 bg-emerald-500/10 px-2.5 py-0.5 rounded-full border border-emerald-500/20">
                    {g.track_count} songs
                  </span>
                </div>
                <div>
                  <h3 className="font-bold text-base text-white group-hover:text-emerald-400 transition-colors capitalize">
                    {g.name}
                  </h3>
                  <p className="text-xs text-zinc-400 mt-1 truncate">
                    Top Artists: {g.artists && g.artists.length > 0 ? g.artists.join(", ") : "Various Artists"}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 pt-2">
                <button
                  onClick={() => handlePlayGenre(g.name)}
                  className="flex-1 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs flex items-center justify-center gap-1.5 cursor-pointer shadow-md transition-all"
                >
                  <Play size={14} fill="black" />
                  <span>Play Mix</span>
                </button>
                <Link
                  href={`/library/songs?genre=${encodeURIComponent(g.name)}`}
                  className="p-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 hover:border-emerald-500/40 text-zinc-400 hover:text-emerald-400 transition-all cursor-pointer"
                  title={`View all ${g.name} songs`}
                >
                  <ArrowRight size={16} />
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
