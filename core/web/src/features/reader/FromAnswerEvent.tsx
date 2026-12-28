import { CalendarOutlined } from "@caseorg/ui/icons";
import type { Anchor } from "@caseorg/viewers/pdf/types";
import { usePassageTools } from "@caseorg/viewers/source/passageTools";
import { Button } from "antd";
import { useState } from "react";

/**
 * CF7: a passage opened from an AI answer's quote offers "New event from this passage", through the reader's own
 * create-event dialog (the passage tools), so the event cites this passage like any other made in the reader.
 */
export function FromAnswerEvent({ code, passage, claim }: { code: string; passage: Anchor; claim?: string }) {
  const tools = usePassageTools();
  const [open, setOpen] = useState(false);
  if (!tools?.items.some((t) => t.key === "event")) return null;
  return (
    <div className="rd-from-answer">
      <span className="muted">Opened from an AI answer.</span>
      <Button size="small" icon={<CalendarOutlined />} onClick={() => setOpen(true)}>
        New event from this passage
      </Button>
      {open && (
        <tools.Dialog
          request={{ code, tool: "event", resolve: () => Promise.resolve(passage), defaultClaim: claim }}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}
