import { Input, Modal, Radio } from "antd";
import { useEffect, useRef, useState } from "react";
import type { ChosenSource, SourceLink } from "../draftsApi";
import { ReferencePickerModal, type PickedTarget } from "../ReferencePickerModal";
import type { CitationRow } from "./citationWords";

type Picked = PickedTarget & { file: { label: string; version?: number; page?: number } };

/** Name the source of a sentence or a quotation: first the file, then the page or a passage this draft already has. */
export function ChooseSource({ code, links, row, onClose, onChoose }: {
  code: string;
  links: SourceLink[];
  /** The citation that needs a source; null: closed. */
  row: CitationRow | null;
  onClose: () => void;
  onChoose: (row: CitationRow, source: ChosenSource) => void;
}) {
  const [picked, setPicked] = useState<Picked | null>(null);
  const [page, setPage] = useState("");
  const [passage, setPassage] = useState<number | null>(null);
  const chosen = useRef(false);
  useEffect(() => {
    chosen.current = false;
    setPicked(null);
  }, [row]);

  const passages = links.filter((l) => l.anchor_id && l.available && l.label === picked?.file.label);
  const typed = page.trim();
  const valid = passage !== null || typed === "" || /^[1-9]\d{0,5}$/.test(typed);

  function choose() {
    if (!row || !picked || !valid) return;
    onChoose(row, passage !== null ? { anchor_id: passage }
      : { label: picked.file.label, version: picked.file.version ?? 1, ...(typed ? { page: Number(typed) } : {}) });
    onClose();
  }

  return (
    <>
      <ReferencePickerModal
        code={code}
        open={!!row && !picked}
        mode="source"
        // The picker closes itself after a choice; only closing it without one ends this.
        onClose={() => { if (!chosen.current) onClose(); }}
        onSelect={(target) => {
          if (!target.file) return;
          chosen.current = true;
          setPicked(target as Picked);
          setPage(target.file.page ? String(target.file.page) : "");
          setPassage(null);
        }}
      />
      <Modal open={!!row && !!picked} title="Choose a source" width={480} destroyOnHidden onCancel={onClose}
        okText="Use this source" okButtonProps={{ disabled: !valid }} onOk={choose}>
        {row && <p className="cite-item-title">{row.paragraph_text}</p>}
        <p><span className="mono">{picked?.file.label}</span> {picked?.target_label.split(" · ").slice(1).join(" · ")}</p>
        {passages.length > 0 && (
          <Radio.Group value={passage ?? 0} onChange={(e) => setPassage(e.target.value || null)} aria-label="Where in the file" className="cite-where">
            <Radio value={0}>A page</Radio>
            {passages.map((l) => (
              <Radio key={l.id} value={l.anchor_id!}>{l.page_label && `${l.page_label}: `}“{(l.original_quote ?? "").slice(0, 120)}”</Radio>
            ))}
          </Radio.Group>
        )}
        {passage === null && (
          <label className="cite-page">
            <span>Page</span>
            <Input autoFocus value={page} inputMode="numeric" status={valid ? undefined : "error"} aria-invalid={!valid}
              onChange={(e) => setPage(e.target.value)} onPressEnter={choose} placeholder="Whole file" />
          </label>
        )}
        <p className="cite-item-note">The file is linked to this draft. Its limits on sharing then apply to the draft too.</p>
      </Modal>
    </>
  );
}
