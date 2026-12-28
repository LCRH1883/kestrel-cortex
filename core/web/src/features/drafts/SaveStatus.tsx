import { Typography } from "antd";
import { formatDate, formatDateTime, formatTime } from "@caseorg/ui/time/zoneTime";
import type { SaveState } from "./draftSaving";

/** `quiet`: one word while all is well (a note): Saving… or Saved, with the revision and time as its tooltip. */
export function SaveStatus({ state, quiet }: { state: SaveState; quiet?: boolean }) {
  let text: string;
  let type: "secondary" | "danger" | "warning" | undefined = "secondary";
  switch (state.kind) {
    case "clean":
    case "saved":
      text = `Saved (rev ${state.rev}, ${fmtTime(state.at)})`;
      break;
    case "dirty":
      text = quiet ? "Saving…" : "Unsaved changes…";
      break;
    case "saving":
      text = "Saving…";
      break;
    case "failed":
      text = "Save failed";
      type = "danger";
      break;
    case "conflict":
      text = `Not saved as current, kept as rev ${state.conflict.saved_revision}`;
      type = "warning";
      break;
  }
  if (state.kind === "clean" || state.kind === "saved") {
    return (
      <Typography.Text type="secondary" role="status" aria-live="polite" title={text} className="num u4-saved">
        Saved{!quiet && <> {shortTime(state.at)}<span className="sr-only"> (rev {state.rev})</span></>}
      </Typography.Text>
    );
  }
  return (
    <Typography.Text type={type} role="status" aria-live="polite" className="num u4-saved">
      {text}
      {state.kind === "failed" && (
        <Typography.Text type="secondary">
          {" "}
          ({state.message})
        </Typography.Text>
      )}
    </Typography.Text>
  );
}

function fmtTime(iso: string): string {
  const sameDay = formatDate(iso) === formatDate(Date.now());
  return sameDay ? formatTime(iso, { seconds: true }) : formatDateTime(iso, { seconds: true });
}

/** "21:01" today, else the date. */
function shortTime(iso: string): string {
  const day = formatDate(iso);
  return day === formatDate(Date.now()) ? formatTime(iso) : day;
}
