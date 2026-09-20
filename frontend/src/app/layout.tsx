import type { Metadata } from "next";
import "./globals.css";
import { PlayerProvider } from "@/context/PlayerContext";
import TopHeader from "@/components/TopHeader";
import Sidebar from "@/components/Sidebar";
import PlayerBar from "@/components/PlayerBar";
import QueueDrawer from "@/components/QueueDrawer";

export const metadata: Metadata = {
  title: "Mizaaj • Personal Music Intelligence",
  description: "AI-Powered Audio & Taste Intelligence System",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="bg-black text-white min-h-screen antialiased flex flex-col">
        <PlayerProvider>
          <TopHeader />
          <div className="flex-1 flex pb-20">
            <Sidebar />
            <main className="flex-1 bg-[#070A10] p-6 overflow-y-auto min-h-[calc(100vh-9rem)]">
              {children}
            </main>
          </div>
          <QueueDrawer />
          <PlayerBar />
        </PlayerProvider>
      </body>
    </html>
  );
}
