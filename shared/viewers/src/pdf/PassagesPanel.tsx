import { Button, Checkbox, Typography } from "antd";
import { useEffect, useMemo, useState } from "react";
import { storedLines } from "./align";
import type { PageBlock, PendingSelection } from "./types";

interface Props {
  page: number;
  block?: PageBlock;
  onUse: (sel: PendingSelection) => void;
}

/**
 * Keyboard-accessible alternative to selecting on the PDF: the stored text
 * lines of this page. Tick the first and last line of the passage.
 */
export function PassagesPanel({ page, block, onUse }: Props) {
  const lines = useMemo(() => storedLines(block?.text ?? ""), [block?.text]);
  const [checked, setChecked] = useState<number[]>([]);
  useEffect(() => setChecked([]), [page, block?.id]);

  if (!block) return <Typography.Text type="secondary">No stored text for this page yet.</Typography.Text>;

  const lo = checked.length ? Math.min(...checked) : -1;
  const hi = checked.length ? Math.max(...checked) : -1;

  function toggle(i: number) {
    setChecked((c) => (c.includes(i) ? c.filter((x) => x !== i) : [...c, i]));
  }

  return (
    <div style={{ display: "grid", gap: 8 }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        Tick the first and last line of the passage. Lines in between are included.
        {block.origin === "ocr" && " This page's text came from OCR."}
      </Typography.Text>
      <div role="group" aria-label={`Stored text lines on PDF page ${page}`} style={{ display: "grid", gap: 0 }}>
        {lines.map((line, i) => {
          const inRange = i >= lo && i <= hi;
          return (
            <Checkbox
              key={line.start}
              checked={checked.includes(i)}
              onChange={() => toggle(i)}
              style={{
                padding: "2px 6px",
                borderRadius: 3,
                background: inRange ? "var(--c-selected)" : undefined,
                fontFamily: "var(--font-serif, Georgia, serif)",
                fontSize: 14,
                lineHeight: "22px",
              }}
            >
              <span className="mono" style={{ color: "var(--c-text-3)", marginRight: 6 }}>
                {i + 1}
              </span>
              {line.text}
            </Checkbox>
          );
        })}
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <Button
          type="primary"
          size="small"
          disabled={lo < 0}
          onClick={() =>
            onUse({
              page,
              start: lines[lo].start,
              end: lines[hi].end,
              preview: lines
                .slice(lo, hi + 1)
                .map((l) => l.text)
                .join("\n"),
            })
          }
        >
          Use {lo < 0 ? "lines" : lo === hi ? `line ${lo + 1}` : `lines ${lo + 1}–${hi + 1}`}
        </Button>
        {checked.length > 0 && (
          <Button size="small" onClick={() => setChecked([])}>
            Clear
          </Button>
        )}
      </div>
    </div>
  );
}
