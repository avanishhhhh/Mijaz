"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Home,
  Compass,
  Music2,
  ListMusic,
  User,
  Disc,
  Dna,
  Download,
  Bot,
  Sparkles,
} from "lucide-react";

export default function Sidebar() {
  const pathname = usePathname();

  const isActive = (path: string) => pathname === path;

  const navItem = (href: string, label: string, Icon: any, highlight = false) => {
    const active = isActive(href);
    return (
      <Link
        href={href}
        className={`flex items-center gap-3 px-3 py-2 rounded-xl font-semibold text-xs transition-all ${
          active
            ? "bg-emerald-500 text-white font-bold shadow-[0_4px_16px_rgba(16,185,129,0.3)] border border-emerald-400/40 translate-x-1"
            : highlight
            ? "bg-zinc-900/80 text-emerald-400 border border-emerald-500/20 hover:bg-zinc-800 hover:text-emerald-300"
            : "text-zinc-400 hover:text-white hover:bg-zinc-900 border border-transparent hover:border-zinc-800"
        }`}
      >
        <Icon size={16} className={active ? "text-white" : highlight ? "text-emerald-400" : "text-zinc-400"} />
        <span>{label}</span>
      </Link>
    );
  };

  return (
    <aside className="w-64 bg-[#000000] border-r border-zinc-800/80 flex flex-col p-4 space-y-6 select-none min-h-[calc(100vh-4rem)]">
      {/* Category: Studio */}
      <div>
        <div className="text-[10px] font-extrabold tracking-wider uppercase text-zinc-500 mb-2 px-2">
          ✦ Studio
        </div>
        <div className="space-y-1">
          {navItem("/", "Home", Home)}
          {navItem("/discover", "Discover", Compass)}
        </div>
      </div>

      {/* Category: Collection */}
      <div>
        <div className="text-[10px] font-extrabold tracking-wider uppercase text-zinc-500 mb-2 px-2">
          📚 Collection
        </div>
        <div className="space-y-1">
          {navItem("/library/songs", "All Songs", Music2)}
          {navItem("/library/playlists", "Playlists", ListMusic)}
          {navItem("/library/artists", "Artists", User)}
          {navItem("/library/genres", "Genres", Disc)}
        </div>
      </div>

      {/* Category: Intelligence */}
      <div>
        <div className="text-[10px] font-extrabold tracking-wider uppercase text-zinc-500 mb-2 px-2">
          🧬 Intelligence
        </div>
        <div className="space-y-1">
          {navItem("/analytics", "Music DNA & Taste", Dna)}
        </div>
      </div>

      {/* Category: Importer */}
      <div>
        <div className="text-[10px] font-extrabold tracking-wider uppercase text-zinc-500 mb-2 px-2">
          🔗 Importer & Sync
        </div>
        <div className="space-y-1">
          {navItem("/ingestion", "YouTube Import & Sync", Download)}
        </div>
      </div>
    </aside>
  );
}
