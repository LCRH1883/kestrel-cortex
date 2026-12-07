import { CopyOutlined, DownloadOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Radio, Select, Skeleton, Typography } from "antd";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, fileUrl, type EvidenceDetail, type VersionSummary } from "@caseorg/api-client/api";
import {
  anchorWhere,
  binderSummary,
  citationText,
  createUse,
  DIRECTIONS,
  type Anchor,
  type Direction,
  type EvidenceUse,
  targetHref,
  targetTitle,
} from "@caseorg/viewers/pdf/types";
import { claimTarget, LinkTargetSelect, targetBody, type LinkTarget } from "@caseorg/viewers/pdf/LinkTargetSelect";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { binderLocationUrl } from "@caseorg/ui/links/urls";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { FlagBadges } from "../evidence/FlagBadges";
import { bytes, kindLabel, shortDate } from "../evidence/kinds";
import { ProcessingStatus } from "../evidence/ProcessingStatus";
import { DirectionDot } from "../evidence/StatusDot";
import { arrowNav, pageOf, passageLine } from "./ReaderLists";
import { evidenceUseItems } from "./readerMenus";

export { CommentsPanel } from "./CommentsPanel";

/** Link an existing passage to an allegation, inline in the right panel. */
function LinkForm({ code, anchor, defaultClaim }: { code: string; anchor: Anchor; defaultClaim?: string }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [claim, setClaim] = useState<LinkTarget | undefined>(claimTarget(defaultClaim));
  const [direction, setDirection] = useState<Direction>("supports");
  const [explanation, setExplanation] = useState("");
  useEffect(() => {
    setClaim(claimTarget(defaultClaim));
    setDirection("supports");
    setExplanation("");
  }, [anchor.id, defaultClaim]);
  const save = useMutation({
    mutationFn: () => createUse(code, { ...targetBody(claim!), anchor_id: anchor.id, direction, explanation }),
    onSuccess: (use) => {
      qc.invalidateQueries({ queryKey: ["matrix", code] });
      qc.invalidateQueries({ queryKey: ["brief", code, use.claim] });
      qc.invalidateQueries({ queryKey: ["claims", code] });
      qc.invalidateQueries({ queryKey: ["uses", code] });
      message.success(`Linked to ${use.target} (${use.direction_label})`);
      setExplanation("");
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <div className="form-rows">
      <PropertyList labelWidth={76}>
        <Prop label="Link to">
          <LinkTargetSelect code={code} value={claim} onChange={setClaim} size="small" />
        </Prop>
        <Prop label="Bears on it">
          <Radio.Group
            size="small"
            aria-label="How it bears on the allegation"
            value={direction}
            onChange={(e) => setDirection(e.target.value)}
            optionType="button"
            options={DIRECTIONS.map((d) => ({ value: d.value, label: d.label }))}
          />
        </Prop>
        <Prop label="Why">
          <Input.TextArea
            aria-label="Explanation"
            autoSize={{ minRows: 1, maxRows: 5 }}
            value={explanation}
            onChange={(e) => setExplanation(e.target.value)}
            placeholder="Why this passage matters (optional)"
          />
        </Prop>
      </PropertyList>
      <div className="row-end">
        <Button size="small" type="primary" disabled={!claim} loading={save.isPending} onClick={() => save.mutate()}>
          Link passage
        </Button>
      </div>
    </div>
  );
}

/** The opened passage (?anchor=): its quote, where it is, what it is linked to, and a form to link it. */
export function PassageTab({
  code,
  anchorId,
  uses,
  defaultClaim,
}: {
  code: string;
  anchorId?: number;
  uses: EvidenceUse[];
  defaultClaim?: string;
}) {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const focus = useQuery({
    queryKey: ["anchor", code, anchorId],
    queryFn: () => api<Anchor>(`proceedings/${code}/anchors/${anchorId}`),
    enabled: !!anchorId,
  });
  if (!anchorId)
    return (
      <div className="empty-line">
        No passage is open. Choose one under <b>Passages</b>, or select text in the document to link or cite it.
      </div>
    );
  if (focus.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (focus.isError)
    return (
      <div className="pad">
        <Alert type="error" showIcon title="The linked passage is not available in this proceeding." />
      </div>
    );
  const a = focus.data;
  const links = uses.filter((u) => u.anchor_id === a.id);
  return (
    <>
      <PanelSection title="Passage">
        <div className="form-rows">
          <div className="quote" aria-label="Quoted passage (as stored)">
            {a.quote || a.description}
          </div>
          <PropertyList labelWidth={76}>
            <Prop label="Where">
              <span className="mono">
                {a.label} v{a.version} · {anchorWhere(a)}
              </span>
            </Prop>
            <Prop label="Text from">{a.origin_label}</Prop>
            {a.alignment?.status === "unresolved" && (
              <Prop label="Status">
                <span className="warn-line">
                  <span className="dot m-warn" aria-hidden />
                  Unresolved: {a.alignment.reason}
                </span>
              </Prop>
            )}
          </PropertyList>
          <div className="row-end" style={{ justifyContent: "flex-start" }}>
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
      <PanelSection title="Linked to" count={links.length}>
        {links.length === 0 ? (
          <span className="muted">Not linked to an allegation yet.</span>
        ) : (
          <div style={{ margin: "0 -12px" }} onKeyDown={arrowNav}>
            {links.map((u) => (
              <ContextMenu
                key={u.id}
                label={`Actions for link to ${u.target}`}
                items={() => evidenceUseItems(code, [u], { navigate, message })}
              >
                <ListRow
                  title={
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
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
      </PanelSection>
      <PanelSection title="Link to an allegation">
        <LinkForm code={code} anchor={a} defaultClaim={defaultClaim} />
      </PanelSection>
    </>
  );
}

/** Every allegation this source version is linked to, with its passages. */
export function LinkedClaimsTab({
  code,
  uses,
  loading,
  anchorId,
  onSelect,
}: {
  code: string;
  uses: EvidenceUse[];
  loading?: boolean;
  anchorId?: number;
  onSelect: (u: EvidenceUse) => void;
}) {
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const groups = useMemo(() => {
    const m = new Map<string, EvidenceUse[]>();
    for (const u of uses) m.set(u.target, [...(m.get(u.target) ?? []), u]);
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }));
  }, [uses]);
  if (loading) return <Skeleton active style={{ padding: 12 }} />;
  if (!groups.length) return <div className="empty-line">No passage of this source is linked to an allegation yet.</div>;
  return (
    <>
      {groups.map(([claim, list]) => (
        <PanelSection
          key={claim}
          title={`${claim} · ${targetTitle(list[0])}`}
          count={list.length}
          extra={
            <Link to={targetHref(code, list[0])} style={{ fontSize: 12 }}>
              Open
            </Link>
          }
        >
          <div style={{ margin: "0 -12px" }} onKeyDown={arrowNav}>
            {list.map((u) => (
              <ContextMenu
                key={u.id}
                label={`Actions for passage ${pageOf(u) ?? ""}`.trim()}
                items={() => evidenceUseItems(code, [u], { navigate, message, onOpen: () => onSelect(u) })}
              >
                <ListRow
                  selected={anchorId === u.anchor_id}
                  title={
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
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

/** Item, version, file, processing and paper (binder) location. */
export function DetailsTab({
  code,
  detail,
  version,
  page,
  paged,
  onVersion,
}: {
  code: string;
  detail: EvidenceDetail;
  version?: VersionSummary;
  page: number;
  paged: boolean;
  onVersion: (v: number) => void;
}) {
  const label = detail.label;
  const v = version?.number;
  const binder = useQuery({
    queryKey: ["binderLocations", code, label, v, page],
    queryFn: () => binderSummary(code, label, v!, page),
    enabled: !!v,
    retry: false,
  });
  const b = binder.data;
  return (
    <>
      <div className="item-head">
        <div className="item-head__title">
          <span className="mono">{label}</span>
          <span>{detail.title}</span>
        </div>
        <FlagBadges flags={detail.flags} />
        {version && (
          <div className="item-actions">
            <Button size="small" href={fileUrl(code, label, version.number)} target="_blank" rel="noreferrer">
              Original
            </Button>
            {version.extraction?.has_reading_copy && (
              <Button size="small" href={fileUrl(code, label, version.number, "reading")} target="_blank" rel="noreferrer">
                OCR reading copy
              </Button>
            )}
            <Button
              size="small"
              type="text"
              icon={<DownloadOutlined />}
              aria-label="Download original"
              title="Download original"
              href={`${fileUrl(code, label, version.number)}&download=1`}
            />
            <span style={{ flex: 1 }} />
            <Link to={`/c/${code}/evidence/${encodeURIComponent(label)}`} style={{ fontSize: 12 }}>
              Evidence record
            </Link>
          </div>
        )}
      </div>
      {version && (
        <PanelSection title="Version">
          <PropertyList labelWidth={88}>
            <Prop label="Version">
              {detail.versions.length > 1 ? (
                <Select
                  size="small"
                  aria-label="Version"
                  value={version.number}
                  onChange={onVersion}
                  style={{ width: "100%" }}
                  options={detail.versions.map((x) => ({ value: x.number, label: `v${x.number} · ${x.original_name}` }))}
                />
              ) : (
                <span className="num">v{version.number}</span>
              )}
            </Prop>
            <Prop label="Kind">{kindLabel(version.kind)}</Prop>
            <Prop label="File">{version.original_name}</Prop>
            <Prop label="Size">
              <span className="num">{bytes(version.size)}</span>
            </Prop>
            <Prop label="Text">
              <ProcessingStatus run={version.extraction} code={code} label={label} version={version.number} />
            </Prop>
            <Prop label="Added">
              <span className="num">{shortDate(version.created_at)}</span>
            </Prop>
            <Prop label="SHA-256">
              <Typography.Text className="mono" style={{ fontSize: 12, wordBreak: "break-all" }} copyable={{ text: version.sha256 }}>
                {version.sha256}
              </Typography.Text>
            </Prop>
          </PropertyList>
        </PanelSection>
      )}
      <PanelSection title={paged ? `Paper · page ${page}` : "Paper"}>
        {binder.isPending ? (
          <span className="muted">Looking up binder placement…</span>
        ) : !b ? (
          <span className="muted">Binder placement is not available.</span>
        ) : (
          <PropertyList labelWidth={88}>
            {b.alias && (
              <Prop label={`Label in ${code}`}>
                <span className="mono">{b.alias}</span>
              </Prop>
            )}
            <Prop label="Binder">
              {b.locations.length === 0 ? (
                <span className="muted">No binder placement for this {paged ? "page" : "item"} in {code}</span>
              ) : (
                b.locations.map((l, i) => (
                  <div key={i} className="mono">
                    <RefLink to={binderLocationUrl(code, l)} title="Open this binder location">
                      {[
                        l.edition != null && `Ed. ${l.edition}`,
                        l.volume != null && `vol. ${l.volume}`,
                        l.tab != null && l.tab !== "" && `tab ${l.tab}`,
                        l.leaf != null && `leaf ${l.leaf}`,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </RefLink>
                  </div>
                ))
              )}
            </Prop>
          </PropertyList>
        )}
      </PanelSection>
    </>
  );
}
