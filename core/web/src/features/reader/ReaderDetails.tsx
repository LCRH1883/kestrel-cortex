import { useQuery } from "@tanstack/react-query";
import { Select, Typography } from "antd";
import type { ReactNode } from "react";
import type { EvidenceDetail, VersionSummary } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLocationUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { binderSummary } from "@caseorg/viewers/pdf/types";
import { FlagChips } from "../evidence/FlagBadges";
import { bytes, fileTag, kindLabel, shortDate } from "../evidence/kinds";
import { ProcessingStatus } from "../evidence/ProcessingStatus";
import { RelatedEvidence } from "../evidence/RelatedEvidence";
import { VersionFiles } from "../evidence/VersionFiles";
import { storedOnLine } from "../settings/storage";
import "../evidence/itemPanel.css";

/** Item, version, file, processing and paper (binder) location. */
export function DetailsTab({
  code,
  detail,
  readOnly,
  version,
  page,
  paged,
  onVersion,
  children,
}: {
  code: string;
  detail: EvidenceDetail;
  readOnly: boolean;
  version?: VersionSummary;
  page: number;
  paged: boolean;
  onVersion: (v: number) => void;
  /** Between the file and its place in the binder: the summary and the translations. */
  children?: ReactNode;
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
  const pages = version?.extraction?.page_count;
  const stored = storedOnLine(version?.storage);
  return (
    <>
      <ItemHead
        label={<RefLink className="id" to={evidenceUrl(code, label)} title="Open the evidence record">{label}</RefLink>}
        tag={version ? fileTag(version.original_name, version.kind) : undefined}
        meta={pages ? `${pages} ${pages === 1 ? "page" : "pages"}` : undefined}
        title={detail.title}
        status={detail.flags?.length ? <FlagChips flags={detail.flags} /> : undefined}
      >
        {stored && <p className="note" role="status">{stored}</p>}
      </ItemHead>
      {!readOnly && !detail.area && <RelatedEvidence key={label} code={code} item={detail} />}
      {version && (
        <PanelSection title="Version">
          <VersionFiles code={code} label={label} version={version} />
          <PropertyList>
            <Prop label="Version">
              {detail.versions.length > 1 ? (
                <Select
                  size="small"
                  aria-label="Version"
                  value={version.number}
                  onChange={onVersion}
                  options={detail.versions.map((x) => ({ value: x.number, label: `Version ${x.number} · ${x.original_name}` }))}
                />
              ) : (
                <span className="num">{version.number}</span>
              )}
            </Prop>
            <Prop label="Kind">{kindLabel(version.reader_kind ?? version.kind)}</Prop>
            <Prop label="File">{version.original_name}</Prop>
            <Prop label="Size">
              <span className="num">{bytes(version.size)}</span>
            </Prop>
            <Prop label="Text">
              <ProcessingStatus run={version.extraction} code={code} label={label} version={version.number} readOnly={readOnly} />
            </Prop>
            <Prop label="Added">
              <span className="num">{shortDate(version.created_at)}</span>
            </Prop>
          </PropertyList>
          <details className="ev-hash">
            <summary>Verify original · SHA-256</summary>
            <Typography.Text className="mono" copyable={{ text: version.sha256 }}>{version.sha256}</Typography.Text>
          </details>
        </PanelSection>
      )}
      {children}
      <PanelSection title={paged ? `Paper · page ${page}` : "Paper"}>
        {binder.isPending ? (
          <span className="muted">Looking up binder placement…</span>
        ) : !b ? (
          <span className="muted">Binder placement is not available.</span>
        ) : (
          <PropertyList>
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
                        l.edition != null && `Edition ${l.edition}`,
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
