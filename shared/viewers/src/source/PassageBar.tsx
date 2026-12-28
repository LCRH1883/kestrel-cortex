import { CloseOutlined, CopyOutlined, FormOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { App as AntApp, Button, Space, Typography } from "antd";
import { useRef, useState, type ReactNode } from "react";
import { LinkToClaimModal } from "../pdf/LinkToClaimModal";
import { citationText, postAnchor, type Anchor } from "../pdf/types";
import { useReadOnly } from "./readOnly";
import { usePassageNote } from "./passageNote";
import { usePassageToolBar } from "./passageTools";
import type { SectionPending } from "./types";

interface Props {
  code: string;
  defaultClaim?: string;
  runId?: number;
  earlierGeneration?: number;
  pending: SectionPending | null;
  /** Shown when nothing is selected (or the selection could not be used). */
  hint?: ReactNode;
  /** Instead of a line above the text: a bar at the foot, there only while something is marked. Its name, e.g. a time. */
  foot?: string;
  error?: string | null;
  onClear: () => void;
}

/**
 * Selection bar for section, image and OCR-text viewers: the server resolves
 * the quote, then "Link to claim" opens the same modal the PDF reader uses and "Note" a note that quotes it.
 */
export function PassageBar({ code, defaultClaim, runId, earlierGeneration, pending, hint, foot, error, onClear }: Props) {
  const { message } = AntApp.useApp();
  const cache = useRef(new Map<string, Promise<Anchor>>());
  const [linkOpen, setLinkOpen] = useState(false);
  const [modalAnchor, setModalAnchor] = useState<Anchor | null>(null);
  const [modalError, setModalError] = useState<string | null>(null);
  const [copying, setCopying] = useState(false);
  const readOnly = useReadOnly();
  const passageTools = usePassageToolBar();
  const note = usePassageNote(code);

  async function ensure(p: SectionPending): Promise<Anchor> {
    const body = { ...p.body, ...(runId && !("rect" in p.body) ? { run_id: runId } : {}), reuse: true };
    const key = JSON.stringify([code, p.key, body]);
    const hit = cache.current.get(key);
    if (hit) return hit;
    const request = postAnchor(code, body).catch((error) => {
      cache.current.delete(key);
      throw error;
    });
    cache.current.set(key, request);
    return request;
  }

  function openLink() {
    if (!pending) return;
    setModalAnchor(null);
    setModalError(null);
    setLinkOpen(true);
    ensure(pending).then(setModalAnchor, (e: Error) => setModalError(e.message));
  }

  async function copy() {
    if (!pending) return;
    setCopying(true);
    try {
      const a = await ensure(pending);
      await navigator.clipboard.writeText(citationText(a, code));
      message.success("Citation copied");
    } catch (e) {
      message.error(`Could not copy the citation: ${(e as Error).message}`);
    } finally {
      setCopying(false);
    }
  }

  if (readOnly) {
    if (foot !== undefined) return null;
    return (
      <div className="pdf-reader__selection">
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          {earlierGeneration != null ? `Read-only · This link opens an earlier reading (generation ${earlierGeneration}).`
            : "Read-only. Nothing can be linked or cited from this copy."}
        </Typography.Text>
      </div>
    );
  }
  const selection = pending && { code, defaultClaim, resolve: () => ensure(pending) };
  const entries = foot !== undefined && selection ? passageTools.entries(selection) : [];
  const event = entries.find((e) => e.key === "event");
  return (
    <>
      {foot !== undefined ? pending && (
        <div className="bulk-bar" role="region" aria-label="Marked moment">
          <b className="num" title={pending.preview}>{foot}</b>
          <Button size="small" icon={<LinkOutlined aria-hidden />} onClick={openLink}>Link to claim</Button>
          {event && <Button size="small" icon={event.icon} data-passage-tool="event" onClick={event.onSelect}>{event.label}</Button>}
          <Button size="small" icon={<FormOutlined aria-hidden />} title="Note from this moment" loading={note.busy !== null}
            onClick={() => note.create(() => ensure(pending))}>Note</Button>
          <MoreMenu label="More for this moment" items={[
            ...entries.filter((e) => e !== event),
            { key: "copy", label: "Copy citation", icon: <CopyOutlined />, onSelect: () => void copy() },
          ]} />
          <Button size="small" icon={<CloseOutlined />} aria-label="Clear" title="Clear" onClick={onClear} />
        </div>
      ) : (
      <div className="pdf-reader__selection" aria-live="polite">
        {pending && selection ? (
          <>
            <Typography.Text strong style={{ fontSize: 13 }}>
              Selected:
            </Typography.Text>
            <span className="preview" title={pending.preview}>
              “{pending.preview}”
            </span>
            <Space size={4} wrap>
              <Button size="small" type="primary" icon={<LinkOutlined aria-hidden />} onClick={openLink}>
                Link to claim
              </Button>
              {passageTools.buttons(selection)}
              <Button size="small" icon={<FormOutlined aria-hidden />} title="Note from this passage" loading={note.busy !== null}
                onClick={() => note.create(() => ensure(pending))}>
                Note
              </Button>
              <Button size="small" icon={<CopyOutlined aria-hidden />} onClick={copy} loading={copying}>
                Copy citation
              </Button>
              <Button size="small" type="text" onClick={onClear}>
                Clear
              </Button>
            </Space>
          </>
        ) : error ? (
          <Typography.Text type="warning" style={{ fontSize: 13 }}>
            {error}
          </Typography.Text>
        ) : (
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            {hint}
          </Typography.Text>
        )}
      </div>
      )}
      {passageTools.dialog}
      <LinkToClaimModal
        open={linkOpen}
        code={code}
        anchor={modalAnchor}
        anchorError={modalError}
        defaultClaim={defaultClaim}
        onClose={() => setLinkOpen(false)}
        onLinked={(use) => {
          message.success(`Linked to ${use.target} (${use.direction_label})`);
          window.getSelection()?.removeAllRanges();
          onClear();
        }}
      />
    </>
  );
}
