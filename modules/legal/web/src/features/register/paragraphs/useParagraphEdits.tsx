import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { useState } from "react";
import { sendParagraphEdit, type ParagraphEditCall } from "../api";
import type { ParagraphEditResponse, ParagraphLabelChange } from "../types";

function summary(changes: ParagraphLabelChange[]): string {
  const shown = changes
    .slice(0, 3)
    .map((c) => `¶ ${c.old} → ¶ ${c.new}`)
    .join(", ");
  const more = changes.length > 3 ? ` and ${changes.length - 3} more` : "";
  return `Renumbered ${changes.length} paragraph${changes.length === 1 ? "" : "s"}: ${shown}${more}.`;
}

/**
 * Sends paragraph edits for one pleading version. Renumbering happens straight away (links stay with
 * their paragraphs; a toast lists the changes). With `preview: true` the edit is dry-run first and,
 * when it would renumber paragraphs that carry allegation links or responses, the user confirms.
 */
export function useParagraphEdits(code: string, familyId: number, versionId: number) {
  const queryClient = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const [busy, setBusy] = useState(false);

  async function send(
    call: ParagraphEditCall,
    opts: { preview?: boolean; done?: string } = {},
  ): Promise<ParagraphEditResponse | null> {
    setBusy(true);
    try {
      if (opts.preview === true) {
        const dry = await sendParagraphEdit(code, familyId, versionId, call, true);
        if (dry.linked > 0) {
          const ok = await new Promise<boolean>((resolve) =>
            modal.confirm({
              title: `Renumber ${dry.changes.length} paragraph${dry.changes.length === 1 ? "" : "s"}?`,
              content: (
                <div style={{ display: "grid", gap: 6 }}>
                  <span>
                    {dry.linked} of them {dry.linked === 1 ? "has" : "have"} allegation links or responses. The links stay
                    with their paragraphs; only the numbers change.
                  </span>
                  <span className="mono" style={{ fontSize: 12 }}>
                    {dry.changes
                      .slice(0, 12)
                      .map((c) => `¶ ${c.old} → ¶ ${c.new}`)
                      .join(" · ")}
                    {dry.changes.length > 12 ? " · …" : ""}
                  </span>
                </div>
              ),
              okText: "Renumber",
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            }),
          );
          if (!ok) return null;
        }
      }
      const res = await sendParagraphEdit(code, familyId, versionId, call);
      queryClient.setQueryData(["register-paragraphs", code, familyId, versionId], res);
      void queryClient.invalidateQueries({ queryKey: ["register", code] });
      void queryClient.invalidateQueries({ queryKey: ["pleadings", code] });
      void queryClient.invalidateQueries({ queryKey: ["claims", code] });
      if (res.changes.length) message.info(summary(res.changes));
      else if (opts.done) message.success(opts.done);
      return res;
    } catch (e) {
      message.error((e as Error).message);
      return null;
    } finally {
      setBusy(false);
    }
  }

  return { send, busy };
}
