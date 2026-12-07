import { CopyOutlined, LinkOutlined } from "@ant-design/icons";
import { App as AntApp, Button, Space, Typography } from "antd";
import { useRef, useState, type ReactNode } from "react";
import { LinkToClaimModal } from "../pdf/LinkToClaimModal";
import { citationText, postAnchor, type Anchor } from "../pdf/types";
import type { SectionPending } from "./types";

interface Props {
  code: string;
  defaultClaim?: string;
  pending: SectionPending | null;
  /** Shown when nothing is selected (or the selection could not be used). */
  hint: ReactNode;
  error?: string | null;
  onClear: () => void;
}

/**
 * Selection bar for section, image and OCR-text viewers: the server resolves
 * the quote, then "Link to claim" opens the same modal the PDF reader uses.
 */
export function PassageBar({ code, defaultClaim, pending, hint, error, onClear }: Props) {
  const { message } = AntApp.useApp();
  const cache = useRef(new Map<string, Anchor>());
  const [linkOpen, setLinkOpen] = useState(false);
  const [modalAnchor, setModalAnchor] = useState<Anchor | null>(null);
  const [modalError, setModalError] = useState<string | null>(null);
  const [copying, setCopying] = useState(false);

  async function ensure(p: SectionPending): Promise<Anchor> {
    const hit = cache.current.get(p.key);
    if (hit) return hit;
    const a = await postAnchor(code, p.body);
    cache.current.set(p.key, a);
    return a;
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

  return (
    <>
      <div className="pdf-reader__selection" aria-live="polite">
        {pending ? (
          <>
            <Typography.Text strong style={{ fontSize: 13 }}>
              Selected:
            </Typography.Text>
            <span className="preview" title={pending.preview}>
              “{pending.preview}”
            </span>
            <Space size={4} wrap>
              <Button size="small" type="primary" icon={<LinkOutlined />} onClick={openLink}>
                Link to claim
              </Button>
              <Button size="small" icon={<CopyOutlined />} onClick={copy} loading={copying}>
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
