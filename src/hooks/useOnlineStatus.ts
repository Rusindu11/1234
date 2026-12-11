"use client";

import { useEffect, useState } from "react";

/** Tracks navigator.onLine and fires `onReconnect` when the connection returns. */
export function useOnlineStatus(onReconnect?: () => void): boolean {
  const [online, setOnline] = useState(true);

  useEffect(() => {
    setOnline(navigator.onLine);
    const up = () => {
      setOnline(true);
      onReconnect?.();
    };
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, [onReconnect]);

  return online;
}
