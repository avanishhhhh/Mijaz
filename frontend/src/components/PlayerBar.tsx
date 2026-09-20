"use client";

import React, { useState, useRef, useEffect } from "react";
import { usePlayer } from "@/context/PlayerContext";
import {
  Play,
  Pause,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
  ListMusic,
  Shuffle,
  Repeat,
  Repeat1,
  Music,
  Tv,
  X,
  Sparkles,
} from "lucide-react";

declare global {
  interface Window {
    YT: any;
    onYouTubeIframeAPIReady: () => void;
  }
}

function formatSeconds(sec: number): string {
  if (isNaN(sec) || sec <= 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

export default function PlayerBar() {
  const [showVideoModal, setShowVideoModal] = useState(false);
  const [isSeeking, setIsSeeking] = useState(false);
  const [seekPreviewTime, setSeekPreviewTime] = useState<number | null>(null);
  const [isApiReady, setIsApiReady] = useState(false);

  const playerRef = useRef<any>(null);
  const playerContainerRef = useRef<HTMLDivElement | null>(null);
  const isPlayerReadyRef = useRef<boolean>(false);
  const currentVideoIdRef = useRef<string | null>(null);

  const {
    currentTrack,
    isPlaying,
    togglePlay,
    setIsPlaying,
    nextTrack,
    prevTrack,
    isShuffle,
    repeatMode,
    toggleShuffle,
    toggleRepeat,
    currentTime,
    setCurrentTime,
    duration,
    setDuration,
    volume,
    setVolume,
    seekTo,
    toggleQueue,
  } = usePlayer();

  const repeatModeRef = useRef(repeatMode);
  repeatModeRef.current = repeatMode;

  const nextTrackRef = useRef(nextTrack);
  nextTrackRef.current = nextTrack;

  // 1. Initialize YouTube IFrame API Script
  useEffect(() => {
    if (typeof window === "undefined") return;

    if (window.YT && window.YT.Player) {
      setIsApiReady(true);
      return;
    }

    const prevReady = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      if (prevReady) prevReady();
      setIsApiReady(true);
    };

    if (!document.getElementById("yt-iframe-api-script")) {
      const tag = document.createElement("script");
      tag.id = "yt-iframe-api-script";
      tag.src = "https://www.youtube.com/iframe_api";
      const firstScriptTag = document.getElementsByTagName("script")[0];
      firstScriptTag?.parentNode?.insertBefore(tag, firstScriptTag);
    }
  }, []);

  // 2. Initialize YouTube Player instance once API is ready
  useEffect(() => {
    if (!isApiReady || playerRef.current || !playerContainerRef.current) return;

    playerRef.current = new window.YT.Player(playerContainerRef.current, {
      height: "100%",
      width: "100%",
      videoId: currentTrack?.youtube_video_id || "",
      playerVars: {
        autoplay: 1,
        controls: 1,
        enablejsapi: 1,
        modestbranding: 1,
        rel: 0,
        origin: typeof window !== "undefined" ? window.location.origin : "",
      },
      events: {
        onReady: (event: any) => {
          isPlayerReadyRef.current = true;
          event.target.setVolume(Math.round(volume * 100));
          if (volume === 0) {
            event.target.mute();
          } else {
            event.target.unMute();
          }

          if (currentTrack?.youtube_video_id) {
            currentVideoIdRef.current = currentTrack.youtube_video_id;
            event.target.loadVideoById(currentTrack.youtube_video_id, 0);
            if (!isPlaying) {
              event.target.pauseVideo();
            }
          }
        },
        onStateChange: (event: any) => {
          // YT.PlayerState: -1 (UNSTARTED), 0 (ENDED), 1 (PLAYING), 2 (PAUSED), 3 (BUFFERING), 5 (CUED)
          if (event.data === 1) {
            setIsPlaying(true);
            const dur = event.target.getDuration();
            if (dur && dur > 0) {
              setDuration(Math.floor(dur));
            }
          } else if (event.data === 2) {
            setIsPlaying(false);
          } else if (event.data === 0) {
            // Song ended
            if (repeatModeRef.current === "one") {
              event.target.seekTo(0, true);
              event.target.playVideo();
            } else {
              nextTrackRef.current();
            }
          }
        },
        onError: (e: any) => {
          console.warn("YouTube Player error:", e);
        },
      },
    });

    return () => {
      if (playerRef.current && typeof playerRef.current.destroy === "function") {
        try {
          playerRef.current.destroy();
        } catch {
          // ignore cleanup errors
        }
        playerRef.current = null;
        isPlayerReadyRef.current = false;
      }
    };
  }, [isApiReady]);

  // 3. Handle Track Change: Load new video in player
  useEffect(() => {
    if (!currentTrack?.youtube_video_id) return;

    setCurrentTime(0);
    setDuration(currentTrack.duration_seconds || 0);

    if (
      isPlayerReadyRef.current &&
      playerRef.current &&
      typeof playerRef.current.loadVideoById === "function"
    ) {
      if (currentVideoIdRef.current !== currentTrack.youtube_video_id) {
        currentVideoIdRef.current = currentTrack.youtube_video_id;
        playerRef.current.loadVideoById(currentTrack.youtube_video_id, 0);
        if (isPlaying) {
          playerRef.current.playVideo();
        }
      }
    }
  }, [currentTrack?.track_id, currentTrack?.youtube_video_id]);

  // 4. Synchronize isPlaying state with YouTube player
  useEffect(() => {
    if (!isPlayerReadyRef.current || !playerRef.current) return;

    try {
      const state = playerRef.current.getPlayerState();
      if (isPlaying && state !== 1 && state !== 3) {
        playerRef.current.playVideo();
      } else if (!isPlaying && state === 1) {
        playerRef.current.pauseVideo();
      }
    } catch {
      // player might be transitioning
    }
  }, [isPlaying]);

  // 5. Synchronize Volume
  useEffect(() => {
    if (!isPlayerReadyRef.current || !playerRef.current) return;

    try {
      playerRef.current.setVolume(Math.round(volume * 100));
      if (volume === 0) {
        playerRef.current.mute();
      } else {
        playerRef.current.unMute();
      }
    } catch {
      // ignore
    }
  }, [volume]);

  // 6. High-Frequency Real-Time Sync Loop for Seekbar & Accurate Duration
  useEffect(() => {
    const interval = setInterval(() => {
      if (
        isPlayerReadyRef.current &&
        playerRef.current &&
        typeof playerRef.current.getCurrentTime === "function"
      ) {
        try {
          const cur = playerRef.current.getCurrentTime();
          const dur = playerRef.current.getDuration();

          if (typeof cur === "number" && !isNaN(cur) && !isSeeking) {
            setCurrentTime(Math.floor(cur));
          }
          if (typeof dur === "number" && !isNaN(dur) && dur > 0) {
            setDuration(Math.floor(dur));
          }
        } catch {
          // ignore polling tick error
        }
      }
    }, 250);

    return () => clearInterval(interval);
  }, [isSeeking, setCurrentTime, setDuration]);

  // Seekbar handlers
  const handleSeekInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    setIsSeeking(true);
    setSeekPreviewTime(Number(e.target.value));
  };

  const handleSeekCommit = (newTime: number) => {
    setIsSeeking(false);
    setSeekPreviewTime(null);
    seekTo(newTime);
    if (
      isPlayerReadyRef.current &&
      playerRef.current &&
      typeof playerRef.current.seekTo === "function"
    ) {
      playerRef.current.seekTo(newTime, true);
    }
  };

  const displayTime = seekPreviewTime !== null ? seekPreviewTime : currentTime;
  const effectiveDuration = duration || currentTrack?.duration_seconds || 0;

  return (
    <>
      <footer className="fixed bottom-0 left-0 right-0 h-20 bg-[#000000]/95 backdrop-blur-md border-t border-zinc-800/80 px-6 flex items-center justify-between z-40 select-none">
        {/* Left: Current Track Meta */}
        <div className="flex items-center gap-3 w-1/4 min-w-[200px]">
          {currentTrack ? (
            <>
              <div
                className="w-12 h-12 rounded-xl bg-zinc-800 border border-zinc-700/50 overflow-hidden flex-shrink-0 relative shadow-md group cursor-pointer"
                onClick={() => setShowVideoModal((prev) => !prev)}
                title="Click to toggle Music Video"
              >
                {currentTrack.cover_url ? (
                  <img
                    src={currentTrack.cover_url}
                    alt=""
                    className="w-full h-full object-cover group-hover:scale-105 transition-transform"
                  />
                ) : (
                  <div className="w-full h-full flex items-center justify-center bg-emerald-500/10 text-emerald-400 font-bold text-lg">
                    🎵
                  </div>
                )}
                <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center">
                  <Tv size={16} className="text-white" />
                </div>
              </div>
              <div className="min-w-0">
                <h4
                  className="text-xs font-extrabold text-white truncate hover:underline cursor-pointer"
                  onClick={() => setShowVideoModal((prev) => !prev)}
                >
                  {currentTrack.clean_title}
                </h4>
                <div className="flex items-center gap-1.5 text-[11px] text-zinc-400 truncate">
                  <span>{currentTrack.primary_artist || "Unknown Artist"}</span>
                  {currentTrack.album_movie && (
                    <>
                      <span className="text-zinc-600">•</span>
                      <span className="text-zinc-500 truncate">{currentTrack.album_movie}</span>
                    </>
                  )}
                </div>
              </div>
            </>
          ) : (
            <div className="flex items-center gap-3">
              <div className="w-12 h-12 rounded-xl bg-zinc-900 border border-zinc-800 flex items-center justify-center text-zinc-600">
                <Music size={20} />
              </div>
              <div>
                <h4 className="text-xs font-bold text-zinc-400">No track selected</h4>
                <p className="text-[11px] text-zinc-600">Select a song to stream</p>
              </div>
            </div>
          )}
        </div>

        {/* Center: Transport Controls & Seekbar */}
        <div className="flex flex-col items-center gap-1.5 w-2/4 max-w-xl">
          <div className="flex items-center gap-5">
            <button
              onClick={toggleShuffle}
              className={`transition-colors cursor-pointer relative p-1 rounded hover:bg-zinc-800/50 ${
                isShuffle
                  ? "text-emerald-400 drop-shadow-[0_0_8px_rgba(16,185,129,0.6)]"
                  : "text-zinc-500 hover:text-white"
              }`}
              title={isShuffle ? "Shuffle: On" : "Shuffle: Off"}
            >
              <Shuffle size={16} />
              {isShuffle && (
                <span className="absolute -bottom-0.5 left-1/2 -translate-x-1/2 w-1 h-1 bg-emerald-400 rounded-full" />
              )}
            </button>

            <button
              onClick={prevTrack}
              className="text-zinc-300 hover:text-white transition-colors cursor-pointer"
              title="Previous Song"
            >
              <SkipBack size={18} />
            </button>

            <button
              onClick={togglePlay}
              className="w-10 h-10 rounded-full bg-emerald-500 hover:bg-emerald-400 text-black flex items-center justify-center shadow-[0_0_15px_rgba(16,185,129,0.4)] hover:scale-105 transition-transform cursor-pointer"
              title={isPlaying ? "Pause" : "Play"}
            >
              {isPlaying ? (
                <Pause size={18} className="fill-black" />
              ) : (
                <Play size={18} className="fill-black ml-0.5" />
              )}
            </button>

            <button
              onClick={nextTrack}
              className="text-zinc-300 hover:text-white transition-colors cursor-pointer"
              title="Next Song"
            >
              <SkipForward size={18} />
            </button>

            <button
              onClick={toggleRepeat}
              className={`transition-colors cursor-pointer relative p-1 rounded hover:bg-zinc-800/50 ${
                repeatMode !== "off"
                  ? "text-emerald-400 drop-shadow-[0_0_8px_rgba(16,185,129,0.6)]"
                  : "text-zinc-500 hover:text-white"
              }`}
              title={`Repeat: ${repeatMode === "off" ? "Off" : repeatMode === "one" ? "One Song" : "All Queue"}`}
            >
              {repeatMode === "one" ? <Repeat1 size={16} /> : <Repeat size={16} />}
              {repeatMode !== "off" && (
                <span className="absolute -bottom-0.5 left-1/2 -translate-x-1/2 w-1 h-1 bg-emerald-400 rounded-full" />
              )}
            </button>
          </div>

          {/* Seekbar */}
          <div className="w-full flex items-center gap-3 text-[10px] font-mono text-zinc-400">
            <span>{formatSeconds(displayTime)}</span>
            <input
              type="range"
              min={0}
              max={effectiveDuration || 100}
              value={displayTime}
              onChange={handleSeekInput}
              onMouseUp={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
              onTouchEnd={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
              className="flex-1 h-1 bg-zinc-800 rounded-lg appearance-none cursor-pointer accent-emerald-500 hover:h-1.5 transition-all"
            />
            <span>{formatSeconds(effectiveDuration)}</span>
          </div>
        </div>

        {/* Right: Audio-Only Badge, On-Demand Video Toggle, Volume & Queue */}
        <div className="flex items-center justify-end gap-3 w-1/4 min-w-[240px]">
          {/* Audio Stream Badge */}
          <div className="hidden lg:flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/20 text-[10px] font-medium text-emerald-400">
            <Sparkles size={11} />
            <span>Audio Stream</span>
          </div>

          {currentTrack && currentTrack.youtube_video_id && (
            <button
              onClick={() => setShowVideoModal((prev) => !prev)}
              className={`p-2 rounded-xl border transition-all cursor-pointer flex items-center gap-1.5 ${
                showVideoModal
                  ? "bg-emerald-500/20 border-emerald-500/40 text-emerald-400 shadow-[0_0_12px_rgba(16,185,129,0.3)]"
                  : "bg-zinc-900 hover:bg-zinc-800 border-zinc-800 text-zinc-400 hover:text-white"
              }`}
              title={showVideoModal ? "Hide Music Video" : "Watch Music Video (On-Demand)"}
            >
              <Tv size={17} />
              <span className="text-[11px] font-semibold hidden xl:inline">
                {showVideoModal ? "Video Active" : "Watch Video"}
              </span>
            </button>
          )}

          <button
            onClick={toggleQueue}
            className="p-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-zinc-400 hover:text-emerald-400 transition-all cursor-pointer"
            title="Up Next Queue"
          >
            <ListMusic size={18} />
          </button>

          <div className="flex items-center gap-2">
            {volume === 0 ? (
              <VolumeX
                size={18}
                className="text-zinc-500 cursor-pointer hover:text-white transition-colors"
                onClick={() => setVolume(0.8)}
              />
            ) : (
              <Volume2
                size={18}
                className="text-zinc-400 cursor-pointer hover:text-white transition-colors"
                onClick={() => setVolume(0)}
              />
            )}
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={volume}
              onChange={(e) => setVolume(Number(e.target.value))}
              className="w-20 h-1 bg-zinc-800 rounded-lg appearance-none cursor-pointer accent-emerald-500"
            />
          </div>
        </div>
      </footer>

      {/* Floating On-Demand Video Viewport (Keeps YouTube player mounted seamlessly in background & pops up on demand) */}
      <div
        className={`fixed bottom-24 right-6 w-96 bg-[#0B0E11]/95 backdrop-blur-xl border border-emerald-500/40 rounded-2xl shadow-2xl p-3 z-50 transition-all duration-300 ease-out ${
          showVideoModal && currentTrack?.youtube_video_id
            ? "opacity-100 translate-y-0 pointer-events-auto scale-100"
            : "opacity-0 translate-y-8 pointer-events-none scale-95"
        }`}
      >
        <div className="flex items-center justify-between pb-2 mb-2 border-b border-zinc-800">
          <span className="text-xs font-bold text-emerald-400 flex items-center gap-1.5">
            <Tv size={14} />
            <span>Music Video (On-Demand Stream)</span>
          </span>
          <button
            onClick={() => setShowVideoModal(false)}
            className="w-6 h-6 rounded-full bg-zinc-900 hover:bg-zinc-800 text-zinc-400 hover:text-white flex items-center justify-center cursor-pointer transition-colors"
            title="Close video view"
          >
            <X size={14} />
          </button>
        </div>
        <div className="w-full aspect-video rounded-xl overflow-hidden bg-black border border-zinc-800 shadow-inner">
          <div ref={playerContainerRef} className="w-full h-full" />
        </div>
      </div>
    </>
  );
}
