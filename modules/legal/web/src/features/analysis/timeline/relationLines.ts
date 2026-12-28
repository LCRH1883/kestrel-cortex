import type { TimelineLink } from "./api";

function edge(rect: DOMRect, dx: number, dy: number): [number, number] {
  const scale = Math.min(rect.width / 2 / Math.abs(dx), rect.height / 2 / Math.abs(dy));
  return [rect.left + rect.width / 2 + dx * scale, rect.top + rect.height / 2 + dy * scale];
}

/** Draw only selected, currently plotted relationships. The labelled list also includes off-axis endpoints. */
export function drawRelationLines(layer: HTMLDivElement, plot: HTMLDivElement, links: TimelineLink[]) {
  const visible = plot.querySelector(".vis-center")?.getBoundingClientRect();
  const origin = layer.getBoundingClientRect();
  const markers = new Map(
    Array.from(plot.querySelectorAll<HTMLElement>("[data-timeline-id]"), (el) =>
      [el.dataset.timelineId, el.closest(".vis-item")?.getBoundingClientRect()] as const),
  );
  const lines = [];
  for (const link of links) {
    const from = markers.get(link.from);
    const to = markers.get(link.to);
    if (!visible || !from?.width || !to?.width) continue;
    const dx = to.left + to.width / 2 - from.left - from.width / 2;
    const dy = to.top + to.height / 2 - from.top - from.height / 2;
    if (dx === 0 && dy === 0) continue;
    const [x1, y1] = edge(from, dx, dy);
    const [x2, y2] = edge(to, -dx, -dy);
    const inPlot = (x: number, y: number) => x >= visible.left && x <= visible.right && y >= visible.top && y <= visible.bottom;
    if (!inPlot(x1, y1) || !inPlot(x2, y2) || (x2 - x1) * dx + (y2 - y1) * dy <= 0) continue;
    const line = document.createElement("div");
    line.className = "tl-relation-line";
    line.style.left = `${x1 - origin.left}px`;
    line.style.top = `${y1 - origin.top}px`;
    line.style.width = `${Math.hypot(x2 - x1, y2 - y1)}px`;
    line.style.transform = `rotate(${Math.atan2(y2 - y1, x2 - x1)}rad)`;
    lines.push(line);
  }
  layer.replaceChildren(...lines);
}
