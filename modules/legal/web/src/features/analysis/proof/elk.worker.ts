// ELK layout for the proof map, off the main thread. The page posts {id, graph} (an ELK graph with
// sized children and edges, already sorted for a deterministic result) and gets back {id, ok, positions} with the
// top-left corner of every node. Nothing else is computed here; layout data never touches case data.
//
// elk.bundled.js contains ELK's own worker shim: when it loads inside a worker it claims `self.onmessage` for ELK's
// internal protocol. This module assigns `self.onmessage` after that import has run, so our handler replaces the
// shim's, and ELK itself runs in-process here (its default FakeWorker) — i.e. in this worker, not in the page.
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";

interface LayoutRequest {
  id: number;
  graph: ElkNode;
}

const elk = new ELK();
// Typed by hand: the project compiles with the DOM lib, and mixing in the "webworker" lib clashes with it.
const scope = self as unknown as {
  onmessage: ((ev: MessageEvent<LayoutRequest>) => void) | null;
  postMessage: (message: unknown) => void;
};

scope.onmessage = async (ev: MessageEvent<LayoutRequest>) => {
  const { id, graph } = ev.data;
  try {
    const out = await elk.layout(graph);
    const positions: Record<string, { x: number; y: number }> = {};
    for (const c of out.children ?? []) positions[c.id] = { x: c.x ?? 0, y: c.y ?? 0 };
    scope.postMessage({ id, ok: true, positions });
  } catch (err) {
    scope.postMessage({ id, ok: false, error: err instanceof Error ? err.message : String(err) });
  }
};
