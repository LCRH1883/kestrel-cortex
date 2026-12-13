import { Typography } from "antd";
import { formatDate, formatDateTime, formatTime } from "@caseorg/ui/time/zoneTime";
import type { SaveState } from "./draftSaving";

export function SaveStatus({ state }: { state: SaveState }) {
  let text: string;
  let type: "secondary" | "success" | "danger" | "warning" | undefined = "secondary";
  switch (state.kind) {
    case "clean":
      text = `Saved (rev ${state.rev}, ${fmtTime(state.at)})`;
      break;
    case "saved":
      text = `Saved (rev ${state.rev}, ${fmtTime(state.at)})`;
      type = "success";
      break;
    case "dirty":
      text = "Unsaved changes…";
      break;
    case "saving":
      text = "Saving…";
      break;
    case "failed":
      text = "Save failed";
      type = "danger";
      break;
    case "conflict":
      text = `Not saved as current — kept as rev ${state.conflict.saved_revision}`;
      type = "warning";
      break;
  }
  return (
    <Typography.Text type={type} role="status" aria-live="polite" className="num" style={{ whiteSpace: "nowrap" }}>
      {text}
      {state.kind === "failed" && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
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
