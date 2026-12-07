import { DownloadOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Skeleton, Tabs, Typography } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, fileUrl, type EvidenceDetail } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { readerHref, sourceUses, targetHref } from "@caseorg/viewers/pdf/types";
import { OcrButton } from "@caseorg/viewers/source/OcrButton";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { ReviewPanel } from "../inbox/ReviewPanel";
import { LinkedTitleRow, pageOf, passageLine } from "../reader/ReaderLists";
import { evidenceUseItems } from "../reader/readerMenus";
import { FlagBadges } from "./FlagBadges";
import { bytes, kindLabel, READABLE, readerLink, shortDate } from "./kinds";
import { ProcessingStatus } from "./ProcessingStatus";
import { DirectionDot } from "./StatusDot";
import "./dense.css";

export function useEvidenceDetail(code: string, label?: string) {
  return useQuery({
    queryKey: ["evidence", code, label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${label}`),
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

/** Item header, versions and copies as property lists. "Open in reader" is the one primary action. */
export function EvidenceDetailsTab({ code, label, detail }: { code: string; label: string; detail: DetailQuery }) {
  const navigate = useNavigate();
  const d = detail.data;
  if (!d) return <DetailState code={code} label={label} detail={detail} />;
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
        {latest && (
          <div className="item-actions">
            {READABLE.has(latest.kind) && (
              <Button type="primary" size="small" onClick={() => navigate(readerLink(code, d.label, latest.number, latest.kind))}>
                Open in reader
              </Button>
            )}
            <Button size="small" href={fileUrl(code, d.label, latest.number)} target="_blank" rel="noreferrer">
              Original
            </Button>
            {latest.extraction?.has_reading_copy && (
              <Button size="small" href={fileUrl(code, d.label, latest.number, "reading")} target="_blank" rel="noreferrer">
                OCR reading copy
              </Button>
            )}
            {(latest.kind === "pdf" || latest.kind === "image") && (
              <OcrButton code={code} label={d.label} version={latest.number} run={latest.extraction} />
            )}
            <Button
              size="small"
              type="text"
              icon={<DownloadOutlined />}
              aria-label="Download original"
              title="Download original"
              href={`${fileUrl(code, d.label, latest.number)}&download=1`}
            />
          </div>
        )}
      </div>

      {versions.map((v) => (
        <PanelSection key={v.number} title={`Version ${v.number}${v === latest ? "" : " (earlier)"}`}>
          <PropertyList>
            <Prop label="File">{v.original_name}</Prop>
            <Prop label="Kind">{kindLabel(v.kind)}</Prop>
            <Prop label="Size">
              <span className="num">{bytes(v.size)}</span>
            </Prop>
            <Prop label="Text">
              <ProcessingStatus run={v.extraction} code={code} label={d.label} version={v.number} />
            </Prop>
            <Prop label="Added">
              <span className="num">{shortDate(v.created_at)}</span>
            </Prop>
            <Prop label="SHA-256">
              <Typography.Text className="mono" style={{ fontSize: 12, wordBreak: "break-all" }} copyable={{ text: v.sha256 }}>
                {v.sha256}
              </Typography.Text>
            </Prop>
          </PropertyList>
          {v !== latest && READABLE.has(v.kind) && (
            <Button type="link" size="small" style={{ padding: 0 }} onClick={() => navigate(readerLink(code, d.label, v.number, v.kind))}>
              Open version {v.number} in reader
            </Button>
          )}
          {v === latest && (
            <p className="note">
              The original is stored read-only; its SHA-256 is checked by <code>verify_vault</code> after a restore.
            </p>
          )}
        </PanelSection>
      ))}

      <PanelSection title="Copies" count={d.acquisitions.length}>
        <div style={{ display: "grid", gap: 12 }}>
          {d.acquisitions.map((a) => (
            <PropertyList key={a.id}>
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
                {a.grants.map((g, i) => (
                  <div key={i}>
                    {g.purpose} · {g.audience} <span className="muted">({g.status})</span>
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

/** Where this item's passages are linked to allegations (latest version). */
export function EvidenceUsesTab({ code, label, detail }: { code: string; label: string; detail: DetailQuery }) {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const latest = detail.data?.versions.reduce((a, b) => (b.number > a.number ? b : a), detail.data.versions[0]);
  const uses = useQuery({
    queryKey: ["uses", code, label, latest?.number],
    queryFn: () => sourceUses(code, label, latest!.number),
    enabled: !!latest,
  });
  if (!detail.data) return <DetailState code={code} label={label} detail={detail} />;
  if (uses.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (uses.isError) return <div className="empty-line">Could not load uses: {uses.error.message}</div>;
  if (!uses.data.length)
    return <div className="empty-line">No passage of {label} is linked to an allegation yet.</div>;
  return (
    <div style={{ padding: "4px 0" }}>
      {uses.data.map((u) => (
        <ContextMenu
          key={u.id}
          label={`Actions for passage linked to ${u.target}`}
          items={() => evidenceUseItems(code, [u], { navigate, message })}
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
            meta={pageOf(u) && <span className="mono">{pageOf(u)}</span>}
            secondary={passageLine(u) || u.direction_label}
            onClick={() =>
              navigate(`${readerHref(code, u.label, u.version, u.page_start, u.anchor_id)}${u.claim ? `&claim=${encodeURIComponent(u.claim)}` : ""}`)
            }
          />
        </ContextMenu>
      ))}
      <p className="note" style={{ padding: "0 12px" }}>
        Version {latest?.number}. Selecting a use opens the passage in the reader.
      </p>
    </div>
  );
}

/** The Details / Review / Uses tabs for one evidence item (right panel or drawer). */
export function useEvidenceTabs(code: string, label?: string): { tabs: PanelTab[]; detail: DetailQuery } {
  const detail = useEvidenceDetail(code, label);
  if (!label) return { tabs: [], detail };
  return {
    detail,
    tabs: [
      { key: "details", label: "Details", children: <EvidenceDetailsTab code={code} label={label} detail={detail} /> },
      {
        key: "review",
        label: "Review",
        children: detail.data ? (
          <ReviewPanel key={detail.data.label} label={detail.data.label} proceeding={code} />
        ) : (
          <DetailState code={code} label={label} detail={detail} />
        ),
      },
      { key: "uses", label: "Uses", children: <EvidenceUsesTab code={code} label={label} detail={detail} /> },
    ],
  };
}

/** Drawer form of the evidence details, for screens that open an item over their own content. */
export function EvidenceDetailDrawer({ code, label, onClose }: { code: string; label?: string; onClose: () => void }) {
  const { tabs, detail } = useEvidenceTabs(code, label);
  const [tab, setTab] = useState("details");
  return (
    <Drawer
      open={!!label}
      onClose={onClose}
      size={460}
      styles={{ body: { padding: 0, background: "var(--c-side)" } }}
      title={
        <span>
          <span className="mono">{label}</span> {detail.data ? `· ${detail.data.title}` : ""}
        </span>
      }
    >
      <Tabs className="ws-tabs" size="small" activeKey={tab} onChange={setTab} items={tabs} />
    </Drawer>
  );
}
