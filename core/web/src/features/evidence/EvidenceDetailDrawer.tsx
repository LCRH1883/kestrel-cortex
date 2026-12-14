import { RecordLinks } from "../links/RecordLinks";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Skeleton, Tabs, Typography } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, fileUrl, type EvidenceDetail, type PassageCarry } from "@caseorg/api-client/api";
import { storedOnLine } from "../settings/storage";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { readerHref, sourceUses, targetHref } from "@caseorg/viewers/pdf/types";
import { OcrButton } from "@caseorg/viewers/source/OcrButton";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { ExhibitLinks } from "../chats/exhibits/ExhibitLinks";
import { ReviewPanel } from "../inbox/ReviewPanel";
import { LinkedTitleRow, pageOf, passageLine } from "../reader/ReaderLists";
import { usePassageMenu } from "../reader/readerMenus";
import { FlagBadges } from "./FlagBadges";
import { LinkedCasesTab } from "./LinkedCasesTab";
import { bytes, canRead, kindLabel, readerLink, shortDate } from "./kinds";
import { ProcessingStatus } from "./ProcessingStatus";
import { GrantChangeLine, RevokeGrantButton } from "./RevokeGrant";
import { EvidencePreview } from "./EvidencePreview";
import { EvidenceOverview } from "./EvidenceOverview";
import { RelatedEvidence } from "./RelatedEvidence";
import { DirectionDot } from "./StatusDot";
import { VersionFiles } from "./VersionFiles";
import "./dense.css";

export function useEvidenceDetail(code: string, label?: string) {
  return useQuery({
    queryKey: ["evidence", code, label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${encodeURIComponent(label!)}`),
    enabled: !!label,
    refetchInterval: (q) =>
      q.state.data?.versions.some((v) => ["pending", "running"].includes(v.extraction?.status ?? "")) ? 3000 : false,
  });
}

type DetailQuery = ReturnType<typeof useEvidenceDetail>;

function DetailState({ code, label, detail }: { code: string; label: string; detail: DetailQuery }) {
  if (detail.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (detail.isError)
    return (
      <div className="pad">
        <Alert
          type="error"
          showIcon
          action={<Button size="small" onClick={() => detail.refetch()}>Retry</Button>}
          title={
            detail.error instanceof ApiError && detail.error.status === 404
              ? `${label} is not available in ${code}`
              : detail.error.message
          }
        />
      </div>
    );
  return null;
}

function PrivateChatLink({ code, label }: { code: string; label: string }) {
  type Bookmark = { review: number; name: string; ranges: [number, number][] };
  const { data } = useQuery({
    queryKey: ["evidence", code, label, "chat-bookmarks"],
    queryFn: () => api<{ links: Bookmark[] }>(
      `proceedings/${code}/chats/bookmarks/${encodeURIComponent(label)}?all=1`),
  });
  if (!data?.links.length) return null;
  return <div>{data.links.map(link => <div key={link.review}>
    <strong>{link.name}</strong>
    {link.ranges.map(([start, end]) => <div key={start}>
      <RefLink to={`${chatsUrl(code)}?review=${link.review}&msg=${start}`}>
        Open private chat at message #{start}{end > start && `–${end}`}
      </RefLink>
    </div>)}
  </div>)}</div>;
}

/** Item header, versions and copies as property lists. "Open in reader" is the one primary action. */
export function EvidenceDetailsTab({ code, label, detail, onRemoved, onLink }: {
  code: string; label: string; detail: DetailQuery; onRemoved: (label: string) => void; onLink?: (label: string) => void;
}) {
  const navigate = useNavigate();
  const d = detail.data;
  if (!d || detail.isError) return <DetailState code={code} label={label} detail={detail} />;
  const versions = [...d.versions].sort((a, b) => b.number - a.number);
  const latest = versions[0];
  return (
    <>
      <div className="item-head">
        <div className="item-head__title">
          <span className="mono">{d.label}</span>
          <span>{d.title}</span>
        </div>
        <FlagBadges flags={d.flags} />
        {!d.area && <RecordLinks code={code} source={`evidence:${d.label}`} />}
        <PrivateChatLink code={code} label={d.label} />
        {d.copied_from && (
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            Copy of <RefLink to={evidenceUrl(code, d.copied_from.label)} className="mono">{d.copied_from.label}</RefLink>
            {d.copied_from.version ? ` v${d.copied_from.version}` : ""}
          </div>
        )}
        {(d.evidence_copies ?? []).length > 0 && (
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            Copies {d.evidence_copies!.map((copy) => (
              <RefLink key={copy} className="mono" to={evidenceUrl(code, copy)}>{copy}{" "}</RefLink>
            ))}
          </div>
        )}
        {(d.old_labels ?? []).length > 0 && (
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            Earlier number: <span className="mono">{d.old_labels!.join(", ")}</span>
          </div>
        )}
        {storedOnLine(latest?.storage) && <div style={{ fontSize: 12, color: "var(--ink-muted)" }} role="status">{storedOnLine(latest?.storage)}</div>}
        {latest && canRead(latest) && (
          <Button type="primary" onClick={() => navigate(readerLink(code, d.label, latest))}>
            {latest.kind === "chat" ? "Open in Chats" : "Open in reader"}
          </Button>
        )}
      </div>

      {!d.area && <RelatedEvidence key={d.label} code={code} item={d} onLink={onLink} />}
      {!d.area && <EvidenceOverview code={code} label={d.label} />}
      <ExhibitLinks code={code} label={d.label} />
      {versions.map((v) => (
        <PanelSection key={v.number} title={`Version ${v.number}${v === latest ? "" : " (earlier)"}`}>
          {v === latest && <VersionFiles code={code} label={d.label} version={v} />}
          <PropertyList labelWidth={72}>
            <Prop label="File">{v.original_name}</Prop>
            <Prop label="Kind">{kindLabel(v.kind)}</Prop>
            <Prop label="Size">
              <span className="num">{bytes(v.size)}</span>
            </Prop>
            <Prop label="Text">
              <div className="item-processing">
                <ProcessingStatus run={v.extraction} code={code} label={d.label} version={v.number} />
                {v === latest && (v.kind === "pdf" || v.kind === "image") && (
                  <OcrButton code={code} label={d.label} version={v.number} run={v.extraction} />
                )}
              </div>
            </Prop>
            {v.passages && (
              <Prop label="Passages">
                <CarriedPassages carry={v.passages} onOpen={(l) => navigate(readerHref(code, d.label, l.version, l.page, l.anchor_id))} />
              </Prop>
            )}
            <Prop label="Added">
              <span className="num">{shortDate(v.created_at)}</span>
            </Prop>
          </PropertyList>
          <details className="ev-hash">
            <summary>Verify original · SHA-256</summary>
            <Typography.Text className="mono" copyable={{ text: v.sha256 }}>{v.sha256}</Typography.Text>
            <p className="note">The original is read-only. Its checksum is verified after a restore.</p>
          </details>
          {v !== latest && (
            <Button type="link" size="small" style={{ paddingLeft: 0 }} href={fileUrl(code, d.label, v.number)} target="_blank" rel="noreferrer">
              Original v{v.number}
            </Button>
          )}
          {v !== latest && canRead(v) && (
            <Button type="link" size="small" style={{ padding: 0 }} onClick={() => navigate(readerLink(code, d.label, v))}>
              Open version {v.number} in {v.kind === "chat" ? "Chats" : "reader"}
            </Button>
          )}
        </PanelSection>
      ))}

      <PanelSection title="Sources and permissions" count={d.acquisitions.length}>
        <div style={{ display: "grid", gap: 12 }}>
          {d.acquisitions.map((a) => (
            <PropertyList key={a.id} labelWidth={96}>
              <Prop label="Obtained">{a.method}</Prop>
              <Prop label="From">{a.received_from || null}</Prop>
              <Prop label="Received">{a.received_on ? <span className="num">{a.received_on}</span> : null}</Prop>
              <Prop label="File name">{a.original_filename}</Prop>
              {a.conditions && (
                <Prop label="Conditions">
                  <span className="warn-line">
                    <span className="dot m-warn" aria-hidden />
                    {a.conditions}
                  </span>
                </Prop>
              )}
              <Prop label={`Permitted in ${code}`}>
                {a.grants.map((g) => (
                  <div key={g.id}>
                    {g.purpose} · {g.audience} <span className="muted">({g.status})</span>
                    <GrantChangeLine change={g.latest_change} />
                    {g.status === "approved" && <RevokeGrantButton code={code} label={d.label} grantId={g.id} onRemoved={onRemoved} />}
                  </div>
                ))}
              </Prop>
            </PropertyList>
          ))}
        </div>
        <p className="note">
          Only copies permitted in {code} are listed. Copies held for other proceedings stay private to them.
        </p>
      </PanelSection>
    </>
  );
}

/** What happened to the earlier version's passages when this file replaced it. */
function CarriedPassages({ carry, onOpen }: { carry: PassageCarry; onOpen: (l: PassageCarry["left"][number]) => void }) {
  return (
    <div>
      <div>
        <span className="num">{carry.moved}</span> moved to this version
        {carry.left.length > 0 && (
          <>
            {" · "}
            <span className="num">{carry.left.length}</span> left on the earlier version: check them
          </>
        )}
      </div>
      {carry.left.map((l) => (
        <div key={l.anchor_id} style={{ fontSize: 12 }}>
          <Button type="link" size="small" style={{ padding: 0, height: "auto", textAlign: "left", whiteSpace: "normal" }} onClick={() => onOpen(l)}>
            v{l.version}
            {l.page ? ` p. ${l.page}` : ""}: “{l.quote}”
          </Button>{" "}
          <span style={{ color: "var(--ink-muted)" }}>
            {l.status === "region" ? "(picture area: no text to match)" : "(text not found in this version)"}
          </span>
        </div>
      ))}
    </div>
  );
}

/** Passage links include earlier versions, even if a replacement could not carry a passage over. */
export function EvidenceUsesTab({ code, label, detail }: { code: string; label: string; detail: DetailQuery }) {
  const navigate = useNavigate();
  const passageMenu = usePassageMenu(code);
  const item = detail.data;
  const uses = useQuery({
    queryKey: ["uses", code, item?.label, "all"],
    queryFn: () => sourceUses(code, item!.label),
    enabled: !!item && !detail.isError,
  });
  if (!item || detail.isError) return <DetailState code={code} label={label} detail={detail} />;
  if (uses.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (uses.isError) return <Alert type="error" title={uses.error.message} action={<Button onClick={() => uses.refetch()}>Retry</Button>} />;
  if (!uses.data.length) {
    const latest = item.versions.at(-1);
    return (
      <div className="pad">
        <p>No passages are linked to an allegation or proposition yet.</p>
        {latest && canRead(latest) && (
          <RefLink to={readerLink(code, item.label, latest)}>Open {item.label} to select a passage</RefLink>
        )}
      </div>
    );
  }
  return (
    <div className="ev-uses">
      {uses.data.map((u) => (
        <ContextMenu
          key={u.id}
          className="ev-use-menu"
          label={`Actions for passage linked to ${u.target}`}
          items={() => passageMenu([u])}
        >
          <LinkedTitleRow
            lead={<DirectionDot direction={u.direction} label={u.direction_label} />}
            links={
              <RefLink to={targetHref(code, u)} title={`Open ${u.target}`}>
                <span className="mono">{u.target}</span>
              </RefLink>
            }
            rest={<span>{u.claim_title ?? u.proposition?.text}</span>}
            hitLabel={`Open passage linked to ${u.target} in the reader`}
            meta={<span className="mono">v{u.version} {pageOf(u)}</span>}
            secondary={passageLine(u) || u.direction_label}
            onClick={() =>
              navigate(`${readerHref(code, u.label, u.version, u.page_start, u.anchor_id)}${u.claim ? `&claim=${encodeURIComponent(u.claim)}` : ""}`)
            }
          />
        </ContextMenu>
      ))}
      <p className="note" style={{ padding: "0 12px" }}>
        Select a passage to read it in the version it cites.
      </p>
    </div>
  );
}

function PreviewTab({ code, label, detail, onLink }: {
  code: string; label: string; detail: DetailQuery; onLink?: (label: string) => void;
}) {
  const item = detail.data;
  if (!item || detail.isError) return <DetailState code={code} label={label} detail={detail} />;
  const latest = item.versions.reduce((a, b) => a.number > b.number ? a : b, item.versions[0]);
  return <>
    <div className="item-head ev-preview-tab">
      <div className="item-head__title"><span className="mono">{item.label}</span><span>{item.title}</span></div>
      <FlagBadges flags={item.flags} />
      <EvidencePreview code={code} label={item.label} version={latest} />
      {latest && (canRead(latest) ? <RefLink to={readerLink(code, item.label, latest)}>
        {latest.kind === "chat" ? "Open in Chats" : "Open in reader"} · v{latest.number}
      </RefLink> : <VersionFiles code={code} label={item.label} version={latest} />)}
    </div>
    {!item.area && <RelatedEvidence key={item.label} code={code} item={item} onLink={onLink} />}
  </>;
}

/** Tabs for one evidence item (right panel or drawer). */
export function useEvidenceTabs(
  code: string, label: string | undefined, onRemoved: (label: string) => void, onLink?: (label: string) => void,
): { tabs: PanelTab[]; detail: DetailQuery } {
  const detail = useEvidenceDetail(code, label);
  if (!label) return { tabs: [], detail };
  return {
    detail,
    tabs: [
      { key: "details", label: "Details", children: <EvidenceDetailsTab key={label} code={code} label={label} detail={detail} onRemoved={onRemoved} onLink={onLink} /> },
      {
        key: "preview", label: "Preview", destroyOnHidden: true,
        children: <PreviewTab code={code} label={label} detail={detail} onLink={onLink} />,
      },
      {
        key: "review",
        label: "Review",
        children: detail.data && !detail.isError ? (
          <ReviewPanel key={detail.data.label} label={detail.data.label} proceeding={code} />
        ) : (
          <DetailState code={code} label={label} detail={detail} />
        ),
      },
      { key: "uses", label: "Uses", children: <EvidenceUsesTab code={code} label={label} detail={detail} /> },
      {
        key: "linked-cases",
        label: "Linked cases",
        children: detail.data && !detail.isError ? <LinkedCasesTab code={code} label={detail.data.label} /> : <DetailState code={code} label={label} detail={detail} />,
      },
    ],
  };
}

/** Drawer form of the evidence details, for screens that open an item over their own content. */
export function EvidenceDetailDrawer({ code, label, onClose }: { code: string; label?: string; onClose: () => void }) {
  const qc = useQueryClient();
  const { tabs, detail } = useEvidenceTabs(code, label, (id) => {
    onClose();
    qc.removeQueries({ queryKey: ["evidence", code, id] });
    qc.removeQueries({ queryKey: ["uses", code, id] });
    void qc.invalidateQueries({ queryKey: ["evidence", code], refetchType: "none" });
  });
  const [tab, setTab] = useState("details");
  return (
    <Drawer
      open={!!label}
      onClose={onClose}
      size={460}
      styles={{ body: { padding: 0, background: "var(--c-side)" } }}
      title={
        <span>
          <span className="mono">{label}</span> {detail.isSuccess ? `· ${detail.data.title}` : ""}
        </span>
      }
    >
      <Tabs className="ws-tabs ws-inspector" size="small" activeKey={tab} onChange={setTab} items={tabs} />
    </Drawer>
  );
}
