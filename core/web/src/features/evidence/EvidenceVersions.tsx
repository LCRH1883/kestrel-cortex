import { shownWords } from "@caseorg/viewers/pdf/cite";
import { WarningOutlined } from "@caseorg/ui/icons";
import { Button, Typography } from "antd";
import { useNavigate } from "react-router-dom";
import { fileUrl, type EvidenceDetail, type PassageCarry } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { readerHref } from "@caseorg/viewers/pdf/types";
import { OcrButton } from "@caseorg/viewers/source/OcrButton";
import { bytes, canRead, kindLabel, readerLink, shortDate } from "./kinds";
import { ProcessingStatus } from "./ProcessingStatus";
import { GrantChangeLine, RevokeGrantButton } from "./RevokeGrant";
import { VersionFiles } from "./VersionFiles";

/** One section per stored version, newest first; earlier versions start closed. */
export function EvidenceVersions({ code, item }: { code: string; item: EvidenceDetail }) {
  const navigate = useNavigate();
  const versions = [...item.versions].sort((a, b) => b.number - a.number);
  const latest = versions[0];
  return versions.map((v) => (
    <PanelSection key={v.number} title={`Version ${v.number}${v === latest ? "" : " (earlier)"}`} defaultOpen={v === latest}>
      {v === latest && <VersionFiles code={code} label={item.label} version={v} />}
      <PropertyList>
        <Prop label="File">{v.original_name}</Prop>
        <Prop label="Kind">{kindLabel(v.reader_kind ?? v.kind)}</Prop>
        <Prop label="Size"><span className="num">{bytes(v.size)}</span></Prop>
        <Prop label="Text">
          <div className="item-processing">
            <ProcessingStatus run={v.extraction} code={code} label={item.label} version={v.number} />
            {v === latest && (v.kind === "pdf" || v.kind === "image") && (
              <OcrButton code={code} label={item.label} version={v.number} run={v.extraction} />
            )}
          </div>
        </Prop>
        {v.passages && (
          <Prop label="Passages">
            <CarriedPassages carry={v.passages} onOpen={(l) => navigate(readerHref(code, item.label, l.version, l.page, l.anchor_id))} />
          </Prop>
        )}
        <Prop label="Added"><span className="num">{shortDate(v.created_at)}</span></Prop>
      </PropertyList>
      <details className="ev-hash">
        <summary>Verify original · SHA-256</summary>
        <Typography.Text className="mono" copyable={{ text: v.sha256 }}>{v.sha256}</Typography.Text>
        <p className="note">The original is read-only. Its checksum is verified after a restore.</p>
      </details>
      {v !== latest && (
        <div className="item-actions">
          <Button size="small" href={fileUrl(code, item.label, v.number)} target="_blank" rel="noreferrer">Original v{v.number}</Button>
          {canRead(v) && <Button size="small" onClick={() => navigate(readerLink(code, item.label, v))}>
            Open version {v.number} in {v.kind === "chat" ? "Chats" : "reader"}
          </Button>}
        </div>
      )}
    </PanelSection>
  ));
}

const CARRY_REASON: Record<PassageCarry["left"][number]["status"], string> = {
  region: "(picture area: no text to match)",
  not_found: "(text not found in this version)",
  several: "(the same words fit more than one place)",
  found: "(same words found; check and choose)",
};

/** What happened to the earlier version's passages when this file replaced it. */
function CarriedPassages({ carry, onOpen }: { carry: PassageCarry; onOpen: (l: PassageCarry["left"][number]) => void }) {
  return (
    <div>
      <div>
        <span className="num">{carry.moved}</span> moved to this version
        {carry.left.length > 0 && <>
          {" · "}<span className="num">{carry.left.length}</span> left on the earlier version: check them
        </>}
      </div>
      {carry.left.map((l) => (
        <div key={l.anchor_id} className="ev-carried">
          <Button type="link" size="small" onClick={() => onOpen(l)}>
            v{l.version}{l.page ? ` p. ${l.page}` : ""}: “{shownWords(l)}”
          </Button>{" "}
          <span className="muted">{CARRY_REASON[l.status] ?? CARRY_REASON.not_found}</span>
        </div>
      ))}
    </div>
  );
}

/** Where each copy came from, and what it may be used for in this case. */
export function SourcesAndPermissions({ code, item, onRemoved }: {
  code: string; item: EvidenceDetail; onRemoved: (label: string) => void;
}) {
  return (
    <PanelSection title="Sources and permissions" count={item.acquisitions.length}>
      <div className="ev-sources">
        {item.acquisitions.map((a) => (
          <PropertyList key={a.id}>
            <Prop label="Obtained">{a.method}</Prop>
            <Prop label="From">{a.received_from || null}</Prop>
            <Prop label="Received">{a.received_on ? <span className="num">{shortDate(a.received_on)}</span> : null}</Prop>
            <Prop label="File name">{a.original_filename}</Prop>
            {a.conditions && <Prop label="Conditions"><span className="ev-conditions"><WarningOutlined /> {a.conditions}</span></Prop>}
            <Prop label={`Permitted in ${code}`}>
              {a.grants.map((g) => (
                <div key={g.id}>
                  {g.purpose} · {g.audience} <span className="muted">({g.status})</span>
                  <GrantChangeLine change={g.latest_change} />
                  {g.status === "approved" && <RevokeGrantButton code={code} label={item.label} grantId={g.id} onRemoved={onRemoved} />}
                </div>
              ))}
            </Prop>
          </PropertyList>
        ))}
      </div>
      <p className="note">Only copies permitted in {code} are listed.</p>
    </PanelSection>
  );
}
