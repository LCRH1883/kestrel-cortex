import { useQueryClient } from "@tanstack/react-query";
import { ClockCircleOutlined, CloseOutlined, FormOutlined, LinkOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { App as AntApp, Button } from "antd";
import { useState } from "react";
import { NewEventModal } from "@caseorg/core-web/features/chronology/EventForms";
import { LinkToClaimModal } from "@caseorg/viewers/pdf/LinkToClaimModal";
import { getAnchor, type Anchor } from "@caseorg/viewers/pdf/types";
import { usePassageNote } from "@caseorg/viewers/source/passageNote";
import { excerptsApi, refreshExcerpts, transcriptsApi, type Transcript } from "./api";
import { cite, rangeLabel, type Ref } from "./transcriptView";

/**
 * The bar at the foot of the page while lines are selected. An excerpt for court, a link to a claim, an event and a
 * note are separate records: making one never makes or changes another.
 */
export function LineActions({ code, transcript, from, to, wording, onClear }: {
  code: string; transcript: Transcript; from: Ref; to: Ref; wording: string; onClear: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const note = usePassageNote(code);
  const [open, setOpen] = useState<"event" | "link" | null>(null);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const [anchorError, setAnchorError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const range = rangeLabel(from, to);
  const where = cite(transcript.label, from, to);
  // The same lines give the same saved passage, so linking after a note does not make a second one.
  const passage = async () => (await transcriptsApi.anchor(code, transcript.id, range)).anchor_id;

  const addExcerpt = async () => {
    setAdding(true);
    try {
      await excerptsApi.create(code, transcript.id, { range });
      refreshExcerpts(qc, code, transcript.id);
      message.success(`Excerpt ${range} added.`);
      onClear();
    } catch (err) {
      message.error((err as Error).message);
    } finally {
      setAdding(false);
    }
  };
  const openLink = () => {
    setAnchor(null);
    setAnchorError(null);
    setOpen("link");
    passage().then((id) => getAnchor(code, id)).then(setAnchor, (e: Error) => setAnchorError(e.message));
  };

  return (
    <>
      <div className="bulk-bar" role="region" aria-label="Selected lines">
        <b className="num" title="Shift-click a line number to select more">{range}</b>
        {from[0] === to[0] && from[1] === to[1] && <span className="tr-shift">Shift-click a line number to select more</span>}
        <Button size="small" icon={<PlusOutlined aria-hidden />} loading={adding} onClick={addExcerpt}>Add to excerpts for court</Button>
        <Button size="small" icon={<LinkOutlined aria-hidden />} onClick={openLink}>Link to claim</Button>
        <Button size="small" icon={<ClockCircleOutlined aria-hidden />} onClick={() => setOpen("event")}>New event</Button>
        <Button size="small" icon={<FormOutlined aria-hidden />} title="Note from these lines" loading={note.busy !== null}
          onClick={() => note.create(async () => ({ id: await passage() }))}>Note</Button>
        <Button size="small" icon={<CloseOutlined />} aria-label="Clear" title="Clear" onClick={onClear} />
      </div>
      <LinkToClaimModal open={open === "link"} code={code} anchor={anchor} anchorError={anchorError} onClose={() => setOpen(null)}
        onLinked={(use) => {
          message.success(`Linked to ${use.target} (${use.direction_label})`);
          onClear();
        }} />
      <NewEventModal code={code} open={open === "event"} title={`New event from ${where}`}
        onClose={() => {
          setOpen(null);
          onClear();
          void qc.invalidateQueries({ queryKey: ["transcript-cites", code, transcript.id] });
        }}
        source={{ anchor: passage, sourceText: where, wording }}>
        <p className="muted">Cite: {where}</p>
      </NewEventModal>
    </>
  );
}
