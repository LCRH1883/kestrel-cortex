"""Bounded, permission-aware path finding over the eligible projection.

Runs only on ``projection.build`` output, so a restricted bridge is never
walked, counted or named. Undirected search: a hop walked against the
recorded direction is marked ``reversed`` and never changes the assertion.
Shortest paths first (hop count, a navigation aid, not a measure of causation
or strength), simple paths only, deterministic order, hard caps on depth,
number of paths and work done.
"""

from __future__ import annotations

from collections import deque

from .projection import Projection, check_roots, edge_payload, natural_key, node_payload

MAX_PATH_DEPTH = 4
MAX_PATHS = 5
WORK_BUDGET = 50_000
NO_PATH = "No eligible connection within these filters."


def _distances(proj: Projection, goal: str, limit: int) -> dict[str, int]:
    dist = {goal: 0}
    queue = deque([goal])
    while queue:
        n = queue.popleft()
        if dist[n] >= limit:
            continue
        for _eid, m, _rev in proj.adj.get(n, []):
            if m not in dist:
                dist[m] = dist[n] + 1
                queue.append(m)
    return dist


def find_paths(
    proj: Projection, start: str, goal: str, *, max_depth: int = MAX_PATH_DEPTH, max_paths: int = MAX_PATHS,
) -> tuple[list[list[tuple[str, str, str, bool]]], bool]:
    """Simple paths start → goal, shortest first. Each path is a list of hops (edge, from, to, reversed).

    Returns (paths, truncated); truncated when the work budget ran out before the caps were met.
    """
    max_depth = max(1, min(int(max_depth), MAX_PATH_DEPTH))
    max_paths = max(1, min(int(max_paths), MAX_PATHS))
    dist = _distances(proj, goal, max_depth)
    if start not in dist:
        return [], False
    found: list[list[tuple[str, str, str, bool]]] = []
    work = 0
    truncated = False

    for length in range(dist[start], max_depth + 1):
        # Depth-first enumeration of simple paths of exactly ``length`` hops, pruned by distance to goal.
        stack = [(start, iter(proj.adj.get(start, [])))]
        on_path = {start}
        hops: list[tuple[str, str, str, bool]] = []
        while stack:
            node, it = stack[-1]
            step = next(it, None)
            if step is None:
                stack.pop()
                on_path.discard(node)
                if hops:
                    hops.pop()
                continue
            work += 1
            if work > WORK_BUDGET:
                truncated = True
                return found, truncated
            eid, m, rev = step
            remaining = length - len(hops) - 1
            if m in on_path or dist.get(m, max_depth + 1) > remaining:
                continue
            if remaining == 0:
                if m == goal:
                    found.append(hops + [(eid, node, m, rev)])
                    if len(found) >= max_paths:
                        return found, truncated
                continue
            if m == goal:
                continue
            hops.append((eid, node, m, rev))
            on_path.add(m)
            stack.append((m, iter(proj.adj.get(m, []))))
    return found, truncated


def paths_payload(
    proj: Projection, start: str, goal: str, *, max_depth: int = MAX_PATH_DEPTH, max_paths: int = MAX_PATHS,
) -> dict:
    """The API response: paths, the nodes and edges they use (graph shape), and a neutral message."""
    check_roots(proj, [start, goal])
    if start == goal:
        from .common import AnalysisError

        raise AnalysisError("Choose two different records.")
    found, truncated = find_paths(proj, start, goal, max_depth=max_depth, max_paths=max_paths)
    order = {c: i for i, c in enumerate(proj.codes)}
    out_paths = []
    node_ids: list[str] = []
    edge_ids: list[str] = []
    for hops in found:
        nodes = [start] + [h[2] for h in hops]
        hop_cases = [proj.edges[h[0]].cases for h in hops]
        common = [c for c in proj.codes if all(c in hc for hc in hop_cases)]
        drawn = sorted({c for hc in hop_cases for c in hc}, key=order.__getitem__)
        out_paths.append({
            "nodes": nodes,
            "hops": [
                {"edge": eid, "from": a, "to": b, "kind": proj.edges[eid].kind, "family": proj.edges[eid].family,
                 "reversed": rev}
                for eid, a, b, rev in hops
            ],
            "length": len(hops),
            # Cases the path draws on; ``common_cases``: cases in which every hop is eligible.
            "cases": drawn,
            "common_cases": common,
        })
        node_ids += [n for n in nodes if n not in node_ids]
        edge_ids += [h[0] for h in hops if h[0] not in edge_ids]
    roots = {start, goal}
    return {
        "paths": out_paths,
        "nodes": [node_payload(proj, n, roots) for n in node_ids],
        "edges": [edge_payload(proj, e) for e in sorted(edge_ids, key=natural_key)],
        "message": None if out_paths else NO_PATH,
        "truncated": truncated,
        "limits": {"max_depth": MAX_PATH_DEPTH, "max_paths": MAX_PATHS},
    }
