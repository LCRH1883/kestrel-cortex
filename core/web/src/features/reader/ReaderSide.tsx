import { passageText } from "@caseorg/viewers/pdf/cite";
import { CloseOutlined, CopyOutlined } from "@caseorg/ui/icons";
import { App as AntApp, Button, Skeleton } from "antd";
import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { anchorWhere, citationText, targetHref, targetTitle, type Anchor, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { samePassage } from "@caseorg/viewers/pdf/linkTargets";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { ListRow, PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { ImportanceControl } from "../evidence/ImportanceControl";
import { DirectionDot } from "../evidence/StatusDot";
import { LinkPassageForm } from "./LinkPassageForm";
import { OnThisPage } from "./OnThisPage";
import { arrowNav, pageOf, passageLine } from "./ReaderLists";
import { usePassageMenu } from "./readerMenus";
import { RelatedPassageEvents } from "./RelatedPassageEvents";

/** The opened passage (?anchor=): its quote, where it is, what it is linked to, and a form to link it. */
export function PassageTab({
  code,
  passage: a,
  uses,
  defaultClaim,
  from,
  readOnly = !!from,
  page,
  media,
  onOpen,
  onClose,
}: {
  code: string;
  passage?: Anchor;
  /** The open page of a paged source; other sources list every linked passage. */
  page?: number;
  /** A recording. */
  media?: boolean;
  onOpen: (use: EvidenceUse) => void;
  /** Back to what the open page is linked to. */
  onClose: () => void;
  uses: EvidenceUse[];
  defaultClaim?: string;
  /** Another case's copy: no form to link the passage there. */
  from?: string;
  readOnly?: boolean;
}) {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const passageMenu = usePassageMenu(code, from);
  if (!a) return <OnThisPage code={code} uses={uses} page={page} media={media} readOnly={readOnly} onOpen={onOpen} menu={passageMenu} />;
  const links = uses.filter((u) => samePassage(a, u));
  const claims = links.filter((use) => use.claim !== null);
  const propositions = links.filter((use) => use.claim === null);
  const groups = [
    { title: "Related claims", uses: claims },
    ...(propositions.length ? [{ title: "Related propositions", uses: propositions }] : []),
  ];
  return (
    <>
      <PanelSection title="Passage" extra={<Button size="small" type="text" icon={<CloseOutlined />} aria-label="Close passage" title="Close passage" onClick={onClose} />}>
        <div className="form-rows">
          <div className="quote" aria-label={a.words ? "Quoted passage" : "Quoted passage (as stored)"}>
            {passageText(a)}
          </div>
          <PropertyList>
            <Prop label="Where">
              <span className="mono">
                {a.label} v{a.version} · {anchorWhere(a)}
              </span>
            </Prop>
            <Prop label="Text from">{a.origin_label}</Prop>
            {!readOnly && (
              <Prop label="Importance"><ImportanceControl code={code} label={a.label} anchorId={a.id} /></Prop>
            )}
            {a.transcript_change && (
              <Prop label="Status">
                <StatusChip tone="warn">Transcript has changed</StatusChip>
                <div className="note">
                  The words above are kept as they were saved.{" "}
                  {a.transcript_change.now ? `The transcript now says: “${a.transcript_change.now}”` : "The transcript has no words here now."}
                </div>
              </Prop>
            )}
            {a.alignment?.status === "unresolved" && (
              <Prop label="Status">
                <StatusChip tone="warn">Text has changed</StatusChip>
                <div className="note">Unresolved: {a.alignment.reason}</div>
              </Prop>
            )}
          </PropertyList>
          <div>
            <Button
              size="small"
              icon={<CopyOutlined />}
              onClick={() =>
                navigator.clipboard.writeText(citationText(a, code)).then(
                  () => message.success("Citation copied"),
                  (e: Error) => message.error(`Could not copy the citation: ${e.message}`),
                )
              }
            >
              Copy citation
            </Button>
          </div>
        </div>
      </PanelSection>
      {groups.map((group) => <PanelSection key={group.title} title={group.title} count={group.uses.length}>
        {group.uses.length === 0 ? (
          <span className="muted">No claims link to this passage.</span>
        ) : (
          <div className="rd-rows" onKeyDown={arrowNav}>
            {group.uses.map((u) => (
              <ContextMenu
                key={u.id}
                className="reader-linked-target"
                label={`Actions for link to ${u.target}`}
                items={() => passageMenu([u])}
              >
                <ListRow
                  title={
                    <span className="rd-line">
                      <DirectionDot direction={u.direction} />
                      <span className="mono">{u.target}</span>
                      <span>{targetTitle(u)}</span>
                    </span>
                  }
                  meta={u.direction_label}
                  secondary={u.explanation || undefined}
                  onClick={() => navigate(targetHref(code, u))}
                />
              </ContextMenu>
            ))}
          </div>
        )}
      </PanelSection>)}
      {!readOnly && <RelatedPassageEvents key={a.id} code={code} anchors={new Set([a.id, ...links.map((use) => use.anchor_id)])} />}
      {!readOnly && (
        <PanelSection title="Link to an allegation or proposition">
          <LinkPassageForm code={code} anchor={a} defaultClaim={defaultClaim} />
        </PanelSection>
      )}
    </>
  );
}

/** Every allegation this source version is linked to, with its passages. */
export function LinkedClaimsTab({
  code,
  from,
  uses,
  loading,
  anchorId,
  onSelect,
}: {
  code: string;
  uses: EvidenceUse[];
  loading?: boolean;
  from?: string;
  anchorId?: number;
  onSelect: (u: EvidenceUse) => void;
}) {
  const passageMenu = usePassageMenu(code, from);
  const groups = useMemo(() => {
    const m = new Map<string, EvidenceUse[]>();
    for (const u of uses) m.set(u.target, [...(m.get(u.target) ?? []), u]);
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }));
  }, [uses]);
  if (loading) return <div className="pad"><Skeleton active /></div>;
  if (!groups.length) return <div className="empty-line">No passages linked in this version.</div>;
  return (
    <>
      {groups.map(([claim, list]) => (
        <PanelSection
          key={claim}
          title={`${claim} · ${targetTitle(list[0])}`}
          count={list.length}
          extra={
            <Link to={targetHref(code, list[0])}>
              Open
            </Link>
          }
        >
          <div className="rd-rows" onKeyDown={arrowNav}>
            {list.map((u) => (
              <ContextMenu
                key={u.id}
                label={`Actions for passage ${pageOf(u) ?? ""}`.trim()}
                items={() => passageMenu([u], () => onSelect(u))}
              >
                <ListRow
                  selected={anchorId === u.anchor_id}
                  title={
                    <span className="rd-line">
                      <DirectionDot direction={u.direction} />
                      {u.direction_label}
                    </span>
                  }
                  meta={pageOf(u) && <span className="mono">{pageOf(u)}</span>}
                  secondary={passageLine(u)}
                  onClick={() => onSelect(u)}
                />
              </ContextMenu>
            ))}
          </div>
        </PanelSection>
      ))}
    </>
  );
}
