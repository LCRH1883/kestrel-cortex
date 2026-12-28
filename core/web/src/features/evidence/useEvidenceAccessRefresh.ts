import { useEffect } from "react";

/** Recheck access after the user returns from another window, tab or browser history entry. */
export function useEvidenceAccessRefresh(refresh: () => void) {
  useEffect(() => {
    const visible = () => { if (!document.hidden) refresh(); };
    const restored = (event: PageTransitionEvent) => { if (event.persisted) visible(); };
    window.addEventListener("focus", visible);
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("pageshow", restored);
    return () => {
      window.removeEventListener("focus", visible);
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("pageshow", restored);
    };
  }, [refresh]);
}
