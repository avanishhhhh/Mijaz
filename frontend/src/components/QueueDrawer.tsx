"use client";

import React from "react";
import { usePlayer } from "@/context/PlayerContext";
import { X, Play, Music, ListOrdered } from "lucide-react";

export default function QueueDrawer() {
  const { queue, currentTrack, playTrack, isQueueOpen, toggleQueue } = usePlayer();

  if (!isQueueOpen) return null;

  return (
    <div className="fixed inset-y-0 right-0 w-80 bg-[#0B0E11] border-l border-zinc-800 shadow-2xl z-50 flex flex-col animate-in slide-in-from-right duration-200">
      {/* Header */}
      <div className="p-4 border-b border-zinc-800 flex items-center justify-between">
        <div className="flex items-center gap-2 text-white font-bold text-sm">
          <ListOrdered size={18} className="text-emerald-400" />
          <span>Up Next Queue</span>
        </div>
        <button
          onClick={toggleQueue}
          className="w-7 h-7 rounded-full bg-zinc-900 hover:bg-zinc-800 text-zinc-400 hover:text-white flex items-center justify-center transition-all"
        >
          <X size={16} />
        </button>
      </div>

      {/* Queue Track List */}
      <div className="flex-1 overflow-y-auto p-4 space-y-2">
        {queue.length === 0 ? (
          <div className="text-center text-zinc-500 py-12 text-xs">
            Queue is empty. Select a track or start a Smart Queue!
          </div>
        ) : (
          queue.map((track, idx) => {
            const isPlayingThis = currentTrack?.track_id === track.track_id;
            return (
              <div
                key={`${track.track_id}-${idx}`}
                onClick={() => playTrack(track, queue)}
                className={`p-2.5 rounded-xl border flex items-center gap-3 cursor-pointer group transition-all ${
                  isPlayingThis
                    ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-400"
                    : "bg-zinc-900/60 border-zinc-800/80 hover:bg-zinc-800/80 text-white"
                }`}
              >
                <div className="w-9 h-9 rounded-lg bg-zinc-800 flex items-center justify-center overflow-hidden flex-shrink-0 relative">
                  {track.cover_url ? (
                    <img src={track.cover_url} alt="" className="w-full h-full object-cover" />
                  ) : (
                    <Music size={16} className="text-zinc-500" />
                  )}
                  <div className="absolute inset-0 bg-black/40 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity">
                    <Play size={14} className="fill-white text-white" />
                  </div>
                </div>
                <div className="flex-1 min-w-0">
                  <h4 className="text-xs font-bold truncate">{track.clean_title}</h4>
                  <p className="text-[10px] text-zinc-400 truncate">{track.primary_artist || "Unknown Artist"}</p>
                </div>
                {isPlayingThis && (
                  <div className="flex items-end gap-0.5 h-3">
                    <div className="w-0.5 bg-emerald-400 animate-wave-1" />
                    <div className="w-0.5 bg-emerald-400 animate-wave-2" />
                    <div className="w-0.5 bg-emerald-400 animate-wave-3" />
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
