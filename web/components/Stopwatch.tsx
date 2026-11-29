"use client";

import { useEffect, useState } from "react";

export function Stopwatch({ running, startedAt }: { running: boolean; startedAt: number | null }) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 100);
    return () => window.clearInterval(timer);
  }, [running, startedAt]);

  const seconds = startedAt ? Math.max(0, now - startedAt) / 1000 : 0;
  return <span className="font-mono text-xs text-slate-500">{seconds.toFixed(1)}s</span>;
}
