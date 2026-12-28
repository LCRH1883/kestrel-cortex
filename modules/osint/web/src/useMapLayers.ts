import { useEffect, useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { downloadOriginal, loadOriginals, originalsKey, originalsPath, type Original } from "./evidenceData";
import { layerFile, maxLayerSize, parseLayer } from "./mapLayers";
import { reviewKey } from "./reviewData";

async function readLayer(id: number, file: Original, signal: AbortSignal) {
  if (file.size > maxLayerSize) throw Error("Choose a region of 8 MiB or less.");
  const response = await fetch(downloadOriginal(id, file.id), { signal, cache: "no-store", credentials: "same-origin" });
  if (!response.ok) throw Error("Cannot open this map file. Check its availability in Evidence.");
  return parseLayer(file.filename, await response.text());
}

export function useMapLayers(id: number) {
  const client = useQueryClient();
  const [active, setActive] = useState<number[]>([]);
  const [target, setTarget] = useState<number>();
  const list = useQuery({ queryKey: originalsKey(id), queryFn: ({ signal }) => loadOriginals(id, signal),
    gcTime: 0, refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const files = list.isSuccess && !list.isFetching ? list.data.filter(f => f.kind === "file" && layerFile.test(f.filename)) : [];
  const selected = files.filter(f => active.includes(f.id));
  const results = useQueries({ queries: selected.map(file => ({
    queryKey: [...originalsKey(id), file.id, "map-layer"], gcTime: 0, retry: false,
    queryFn: ({ signal }: { signal: AbortSignal }) => readLayer(id, file, signal),
  })) });
  const layers = selected.map((file, index) => {
    const query = results[index];
    return { file, query, features: query.isSuccess && !query.isFetching ? query.data : [] };
  });
  useEffect(() => {
    if (list.isSuccess && !list.isFetching)
      setActive(prev => prev.filter(key => list.data.some(f => f.id === key)));
  }, [list.data, list.isFetching, list.isSuccess]);
  function show(key: number) {
    setActive(prev => prev.includes(key) ? prev : [...prev, key]);
    setTarget(key);
  }
  function hide(key: number) {
    setActive(prev => prev.filter(n => n !== key));
    if (target === key) setTarget(undefined);
  }
  const save = useMutation({
    mutationFn: async ({ file, label, request }: { file: File; label?: string; request: string }) => {
      if (!layerFile.test(file.name) || file.size > maxLayerSize) throw Error("Choose an .osm or .geojson file up to 8 MiB.");
      parseLayer(file.name, await file.text());
      const body = new FormData();
      body.set("file", file);
      body.set("request_id", request);
      if (label) body.set("title", "Map drawing · " + label);
      body.set("limitations", label ? "Analyst drawing. Independently verify the location against cited evidence."
        : "Offline reference map. Verify coverage, accuracy and attribution before use.");
      return api<Original>(originalsPath(id), { method: "POST", body });
    },
    onSuccess: async original => {
      void client.invalidateQueries({ queryKey: reviewKey(id) });
      await client.invalidateQueries({ queryKey: originalsKey(id), exact: true });
      show(original.id);
    },
  });
  return { list, files, layers, save, show, hide, target, setTarget, full: active.length >= 3 };
}
