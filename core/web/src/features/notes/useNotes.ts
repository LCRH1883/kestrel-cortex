import { useEffect } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { notesApi, notesKey } from "./notesApi";

const carried = new Set<string>();

/** A case's notes, newest edit first. The text of the old single notes box becomes the first note, once. */
export function useNotes(code: string, q = "") {
  const queryClient = useQueryClient();
  const list = useQuery({
    queryKey: [...notesKey(code), "list", q],
    queryFn: () => notesApi.list(code, q),
    enabled: !!code,
    placeholderData: keepPreviousData,
  });
  const earlier = list.data?.earlier_text;
  useEffect(() => {
    if (!earlier || carried.has(code)) return;
    carried.add(code);
    notesApi.carryOver(code).then(
      () => queryClient.invalidateQueries({ queryKey: notesKey(code) }),
      () => carried.delete(code),
    );
  }, [earlier, code, queryClient]);
  return list;
}
