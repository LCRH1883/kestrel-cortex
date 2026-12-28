import { passageText } from "@caseorg/viewers/pdf/cite";
import { FilePdfOutlined, PartitionOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { propositionUrl, readerUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { evidenceUseItems } from "./claimMenus";
import { locatorOf, openWords } from "./EvidenceUses";
import type { UseWithPaper } from "./legalApi";
import { useMenuKit } from "./menuKit";
import { ProposeMembership } from "./ProposeMembership";
import { PaperLine, TextAction } from "./ui";

/** One linked passage: its exact words, then where they are. Less used actions are under ⋯ and on right-click. */
export function EvidenceUseRow({ code, localId, use: u, isOpen, onOpen, onRemove, onProposeCredit, proposing }: {
  code: string;
  localId: string;
  use: UseWithPaper;
  isOpen: boolean;
  onOpen: () => void;
  onRemove: () => void;
  /** Set when the passage is a ledger row that can suggest a credit event. */
  onProposeCredit?: () => void;
  proposing?: boolean;
}) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const reader = readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id });
  const items = () => [
    ...evidenceUseItems(kit, code, u, { openHere: onOpen, openReader: () => navigate(reader), remove: onRemove }),
    { type: "divider" as const },
    {
      key: "trace", label: "Trace connections", icon: <PartitionOutlined />,
      onSelect: () => navigate(`/c/${code}/analysis/map?root=use:${u.id}&depth=2&sel=use:${u.id}`),
    },
  ];
  const open = openWords(u);
  // A recording can be linked by its time alone; the note line then says that no words are quoted.
  const words = passageText(u);
  const notes = [
    u.origin !== "embedded" && (u.origin === "ocr" ? "OCR text" : u.origin_label ?? u.origin),
    u.review_status === "draft" && "Draft",
    u.also_received_note,
  ].filter(Boolean).join(" · ");
  return (
    <article data-use-id={u.id} className="cl-row cl-use" aria-current={isOpen ? "true" : undefined} {...bind(items)}>
      {menu}
      {words && <div className="quote">“{words}”</div>}
      <div className="cl-use-line">
        <RefLink to={reader} title={`Open ${u.label} version ${u.version} in the reader`}>
          <span className="id">{u.label}</span>{u.version > 1 && ` v${u.version}`} {locatorOf(u).replace(/^PDF /, "")}
        </RefLink>
        {!u.claim && u.proposition && (
          <RefLink to={propositionUrl(code, u.proposition.local_id)} title={u.proposition.text}>
            Via {u.proposition.local_id}
          </RefLink>
        )}
        {notes && <span className="cl-meta">{notes}</span>}
        <span className="cl-acts">
          <TextAction icon={<FilePdfOutlined aria-hidden />} className={isOpen ? "is-on" : undefined} aria-pressed={isOpen}
            aria-label={open} title={`${open}, beside the claim`} onClick={onOpen} />
          <MoreMenu label={`More actions for ${u.label}`} items={items()} />
        </span>
      </div>
      {u.explanation && <div className="cl-note">{u.explanation}</div>}
      {u.proposition && (
        <div className="cl-line cl-line--acts">
          {onProposeCredit && <TextAction disabled={proposing} onClick={onProposeCredit}>Propose credit event</TextAction>}
          <ProposeMembership code={code} claim={localId} useId={u.id} />
        </div>
      )}
      {!!u.paper?.length && <div className="cl-use-paper"><PaperLine code={code} paper={u.paper} /></div>}
    </article>
  );
}
