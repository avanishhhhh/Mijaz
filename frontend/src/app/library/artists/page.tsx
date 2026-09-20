"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { fetchApi } from "@/lib/api";
import { usePlayer } from "@/context/PlayerContext";
import { User, Search, Radio, Play, ArrowRight } from "lucide-react";

export default function ArtistsPage() {
  const router = useRouter();
  const { playTrack } = usePlayer();
  const [artists, setArtists] = useState<any[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function loadArtists() {
      try {
        const res = await fetchApi<any>("/library/artists");
        setArtists(res.artists || []);
      } catch (err) {
        console.error("Failed to load artists:", err);
      } finally {
        setLoading(false);
      }
    }
    loadArtists();
  }, []);

  async function handlePlayArtist(artistName: string) {
    try {
      const res = await fetchApi<any>(`/library/tracks?search=${encodeURIComponent(artistName)}&limit=100`);
      if (res.tracks && res.tracks.length > 0) {
        playTrack(res.tracks[0], res.tracks);
      }
    } catch (err) {
      console.error("Failed to play artist tracks:", err);
    }
  }

  const filtered = artists.filter((a) =>
    a.name.toLowerCase().includes(search.toLowerCase().trim())
  );

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-extrabold text-white tracking-tight">Artists Collection</h1>
          <p className="text-xs text-zinc-400 mt-1">Explore all primary artists and composers collected in your vault.</p>
        </div>

        <div className="relative w-64">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500" size={16} />
          <input
            type="text"
            placeholder="Search artist..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-1.5 bg-zinc-900 border border-zinc-800 rounded-xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-500/50"
          />
        </div>
      </div>

      {loading ? (
        <div className="p-12 text-center text-zinc-500 text-xs">Loading artists...</div>
      ) : filtered.length === 0 ? (
        <div className="p-12 glass-card text-center text-zinc-500 text-xs">No artists found.</div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-5">
          {filtered.map((artist, idx) => {
            const photoUrl = artist.image_url || artist.sample_tracks?.[0]?.cover_url;

            return (
              <div
                key={idx}
                className="p-4 rounded-2xl glass-card text-center group hover:-translate-y-1 transition-all flex flex-col justify-between"
              >
                <div>
                  <div className="w-20 h-20 rounded-full bg-zinc-900 border border-zinc-800 flex items-center justify-center mx-auto mb-3 text-zinc-600 group-hover:border-emerald-500/40 transition-all shadow-lg overflow-hidden relative">
                    {photoUrl ? (
                      <img
                        src={photoUrl}
                        alt={artist.name}
                        className="w-full h-full object-cover group-hover:scale-110 transition-transform duration-300"
                        onError={(e) => {
                          (e.target as HTMLElement).style.display = "none";
                        }}
                      />
                    ) : (
                      <User size={32} className="text-zinc-500 group-hover:text-emerald-400 transition-colors" />
                    )}
                  </div>
                  <h3 className="font-bold text-sm text-white truncate group-hover:text-emerald-400 transition-colors">
                    {artist.name}
                  </h3>
                  <p className="text-[11px] text-zinc-400 font-mono mt-0.5">{artist.track_count} tracks</p>
                </div>

                <div className="flex items-center gap-2 mt-4">
                  <button
                    onClick={() => handlePlayArtist(artist.name)}
                    className="flex-1 py-1.5 rounded-xl bg-zinc-900 hover:bg-emerald-500 hover:text-black border border-zinc-800 text-[11px] font-bold flex items-center justify-center gap-1.5 transition-all cursor-pointer"
                  >
                    <Radio size={14} />
                    <span>Radio</span>
                  </button>
                  <Link
                    href={`/library/songs?search=${encodeURIComponent(artist.name)}`}
                    className="p-1.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-400 hover:text-white transition-all"
                  >
                    <ArrowRight size={14} />
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
