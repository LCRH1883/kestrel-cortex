import { CheckList } from "@caseorg/ui/shell/CheckList";
import type { CheckItem } from "@caseorg/ui/shell/checkItems";
import { Modal } from "antd";
import { useRef, useState } from "react";
import { copyFacts, type CopyFact } from "./copyFacts";
import type { CitationState } from "./citationWords";
import type { Citations } from "./useCitations";

/** What the app found in the citations, before a copy is made. Nothing to look at: nothing here. */
function CopyFacts({ facts, onRetry, onShow }: { facts: CopyFact[]; onRetry: () => void; onShow: (state: CitationState) => void }) {
  if (!facts.length) return null;
  const items: CheckItem[] = facts.map(({ link, ...fact }) => ({
    ...fact,
    link: !link ? undefined : link === "retry" ? { label: "Try again", onClick: onRetry }
      : { label: "Show", onClick: () => onShow(link) },
  }));
  return <CheckList label="Citations in this copy" items={items} />;
}

interface Copy { title: string; go: string; make: () => void }

/** Shows the citations that are open before a copy is made. It never stops one: with nothing open the copy is made at once. */
export function useBeforeCopy(citations: Citations, revision: number) {
  const [copy, setCopy] = useState<Copy | null>(null);
  const [open, setOpen] = useState(false);
  const facts = copyFacts(citations.check, revision, citations);
  const close = () => setOpen(false);
  // The panel is opened once the window is gone: a closing window gives the focus back to its button.
  const wanted = useRef<CitationState | null>(null);
  const closed = () => {
    if (wanted.current) citations.show(wanted.current);
    wanted.current = null;
  };
  const list = (leave: () => void) => (
    <CopyFacts facts={facts} onRetry={citations.retry} onShow={(state) => { wanted.current = state; leave(); }} />
  );
  return {
    /** The lines for another window that closes with `leave` and calls `closed` when it is gone. */
    list,
    closed,
    /** Make the copy now, or after the person has seen what is open. */
    before: (next: Copy) => {
      if (!facts.length) return next.make();
      setCopy(next);
      setOpen(true);
    },
    dialog: (
      <Modal title={copy?.title} open={open} width={480} onCancel={close} okText={copy?.go} destroyOnHidden
        afterClose={closed}
        onOk={() => { close(); copy?.make(); }}>
        {facts.length > 0
          ? list(close)
          : <p>All citations are checked by the app.</p>}
        <p className="cite-item-note">The app compares words. You can go on either way.</p>
      </Modal>
    ),
  };
}
