"use client";

import React, { createContext, useContext, useState, useEffect } from "react";
import { fetchApi } from "@/lib/api";

export interface Track {
  track_id: number;
  clean_title: string;
  primary_artist?: string;
  album_movie?: string;
  album?: string;
  composer?: string;
  genre?: string;
  moods?: string[];
  release_year?: number;
  duration_seconds?: number;
  youtube_video_id?: string;
  cover_url?: string;
  language?: string;
  era_decade?: string;
  bpm?: number | null;
  camelot_key?: string | null;
  musical_key?: string | null;
  loudness_lufs?: number | null;
  spectral_centroid?: number | null;
  lyricist?: string;
  actors_featured?: string[];
  track_type?: string;
}

export type RepeatMode = "off" | "all" | "one";

interface PlayerContextType {
  currentTrack: Track | null;
  isPlaying: boolean;
  queue: Track[];
  queueIndex: number;
  volume: number;
  currentTime: number;
  duration: number;
  isQueueOpen: boolean;
  isAdminOpen: boolean;
  isShuffle: boolean;
  repeatMode: RepeatMode;
  playTrack: (track: Track, newQueue?: Track[]) => void;
  togglePlay: () => void;
  setIsPlaying: (playing: boolean) => void;
  nextTrack: () => void;
  prevTrack: () => void;
  toggleShuffle: () => void;
  toggleRepeat: () => void;
  setVolume: (v: number) => void;
  setCurrentTime: React.Dispatch<React.SetStateAction<number>>;
  setDuration: (d: number) => void;
  seekTo: (time: number) => void;
  toggleQueue: () => void;
  toggleAdmin: () => void;
  syncAndRefreshCache: () => Promise<any>;
}

const PlayerContext = createContext<PlayerContextType | undefined>(undefined);

export function PlayerProvider({ children }: { children: React.ReactNode }) {
  const [currentTrack, setCurrentTrack] = useState<Track | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [queue, setQueue] = useState<Track[]>([]);
  const [queueIndex, setQueueIndex] = useState(0);
  const [volume, setVolumeState] = useState(0.8);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [isQueueOpen, setIsQueueOpen] = useState(false);
  const [isAdminOpen, setIsAdminOpen] = useState(false);
  const [isShuffle, setIsShuffle] = useState(false);
  const [repeatMode, setRepeatMode] = useState<RepeatMode>("all");

  const playTrack = (track: Track, newQueue?: Track[]) => {
    setCurrentTrack(track);
    setIsPlaying(true);
    setCurrentTime(0);
    setDuration(track.duration_seconds || 0);
    if (newQueue) {
      setQueue(newQueue);
      const idx = newQueue.findIndex((t) => t.track_id === track.track_id);
      setQueueIndex(idx >= 0 ? idx : 0);
    }
  };

  const togglePlay = () => {
    if (!currentTrack && queue.length > 0) {
      playTrack(queue[0]);
      return;
    }
    setIsPlaying((prev) => !prev);
  };

  const toggleShuffle = () => setIsShuffle((prev) => !prev);

  const toggleRepeat = () => {
    setRepeatMode((prev) => {
      if (prev === "off") return "all";
      if (prev === "all") return "one";
      return "off";
    });
  };

  const nextTrack = () => {
    if (queue.length === 0) return;

    if (repeatMode === "one" && currentTrack) {
      setCurrentTime(0);
      setIsPlaying(true);
      return;
    }

    if (isShuffle && queue.length > 1) {
      let randomIdx = Math.floor(Math.random() * queue.length);
      if (randomIdx === queueIndex) {
        randomIdx = (randomIdx + 1) % queue.length;
      }
      setQueueIndex(randomIdx);
      playTrack(queue[randomIdx]);
      return;
    }

    const nextIdx = queueIndex + 1;
    if (nextIdx >= queue.length) {
      if (repeatMode === "all") {
        setQueueIndex(0);
        playTrack(queue[0]);
      } else {
        setIsPlaying(false);
        setCurrentTime(0);
      }
    } else {
      setQueueIndex(nextIdx);
      playTrack(queue[nextIdx]);
    }
  };

  const prevTrack = () => {
    if (queue.length === 0) return;

    if (currentTime > 3) {
      setCurrentTime(0);
      return;
    }

    if (isShuffle && queue.length > 1) {
      let randomIdx = Math.floor(Math.random() * queue.length);
      if (randomIdx === queueIndex) {
        randomIdx = (randomIdx - 1 + queue.length) % queue.length;
      }
      setQueueIndex(randomIdx);
      playTrack(queue[randomIdx]);
      return;
    }

    const prevIdx = (queueIndex - 1 + queue.length) % queue.length;
    setQueueIndex(prevIdx);
    playTrack(queue[prevIdx]);
  };

  const setVolume = (v: number) => {
    setVolumeState(v);
  };

  const seekTo = (t: number) => {
    setCurrentTime(t);
  };

  const toggleQueue = () => setIsQueueOpen(!isQueueOpen);
  const toggleAdmin = () => setIsAdminOpen(!isAdminOpen);

  const syncAndRefreshCache = async () => {
    try {
      const res = await fetchApi<any>("/admin/sync-cache", { method: "POST" });
      return res;
    } catch (err) {
      console.error("Failed sync & refresh cache:", err);
      throw err;
    }
  };

  return (
    <PlayerContext.Provider
      value={{
        currentTrack,
        isPlaying,
        queue,
        queueIndex,
        volume,
        currentTime,
        duration,
        isQueueOpen,
        isAdminOpen,
        isShuffle,
        repeatMode,
        playTrack,
        togglePlay,
        setIsPlaying,
        nextTrack,
        prevTrack,
        toggleShuffle,
        toggleRepeat,
        setVolume,
        setCurrentTime,
        setDuration,
        seekTo,
        toggleQueue,
        toggleAdmin,
        syncAndRefreshCache,
      }}
    >
      {children}
    </PlayerContext.Provider>
  );
}

export function usePlayer() {
  const ctx = useContext(PlayerContext);
  if (!ctx) throw new Error("usePlayer must be used within PlayerProvider");
  return ctx;
}

