import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { notesApi, type NoteLink } from "./notesApi";

/** The record the screen shows now, with the address of that exact place in it. */
export function useScreenRecord(code: string): { record: NoteLink; path: string } | null {
  const { pathname, search } = useLocation();
  const path = pathname + search;
  const here = useQuery({
    queryKey: ["notes", code, "screen", path],
    queryFn: () => notesApi.about(code, { path }),
    enabled: pathname.startsWith(`/c/${encodeURIComponent(code)}/`),
    retry: false,
    staleTime: 60_000,
  });
  return here.data?.record ? { record: here.data.record, path } : null;
}
