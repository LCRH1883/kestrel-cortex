import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { readingKeys, recordPagesSeen, versionReading, type ReadingProgress } from "@caseorg/api-client/reading";
import { DWELL_MS, PageSeenTracker } from "./readingProgress";

const FLUSH_MS = 4000;

/**
 * Records the pages of a paged source this person has had on screen for about a second, in batches, and returns
 * their progress through the version. Nothing is recorded when `enabled` is false (a read-only linked-case copy).
 */
export function useReadingProgress(code: string, label: string, version: number | undefined, page: number,
  enabled: boolean) {
  const cache = useQueryClient();
  const key = readingKeys.version(code, label, version ?? 0);
  const progress = useQuery({
    queryKey: key,
    queryFn: () => versionReading(code, label, version!),
    enabled: enabled && !!version,
  });
  const tracker = useRef<PageSeenTracker | null>(null);
  if (tracker.current === null) tracker.current = new PageSeenTracker();
  useEffect(() => {
    if (progress.data?.seen) tracker.current!.learn(progress.data.seen);
  }, [progress.data?.seen]);

  const flush = useRef<() => void>(() => {});
  flush.current = () => {
    const t = tracker.current!;
    const pages = t.take();
    if (!enabled || !version || !pages.length) return;
    recordPagesSeen(code, label, version, pages, t.lastPage ?? undefined)
      .then((data: ReadingProgress) => {
        cache.setQueryData(key, data);
        cache.invalidateQueries({ queryKey: readingKeys.case(code) });
      })
      .catch(() => t.giveBack(pages)); // try again with the next batch
  };

  useEffect(() => {
    if (!enabled || !version) return;
    const t = tracker.current!;
    const visible = () => (document.visibilityState === "hidden" ? null : page);
    t.show(visible(), Date.now());
    const dwell = window.setTimeout(() => t.tick(Date.now()), DWELL_MS + 50);
    const onVisibility = () => {
      t.show(visible(), Date.now());
      if (document.visibilityState === "hidden") flush.current();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearTimeout(dwell);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled, version, page]);

  useEffect(() => {
    if (!enabled || !version) return;
    const timer = window.setInterval(() => {
      tracker.current!.tick(Date.now());
      flush.current();
    }, FLUSH_MS);
    return () => {
      window.clearInterval(timer);
      tracker.current!.show(null, Date.now());
      flush.current(); // leaving the reader: send what was seen
    };
  }, [enabled, version]);

  return progress.data;
}
