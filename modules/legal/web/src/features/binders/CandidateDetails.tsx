import { Button } from "antd";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLookupUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { EditionState, location } from "./binderParts";
import { claimIds, INTERPRETATION_LABEL } from "./LookupResults";
import { LEAF_KIND_LABEL, readerUrl, type Candidate } from "./types";

/** Right: one lookup match. */
export function CandidateDetails({
  code,
  candidate: r,
  onShowInMap,
}: {
  code: string;
  candidate: Candidate;
  onShowInMap: (c: Candidate) => void;
}) {
  const navigate = useNavigate();
  return (
    <>
      <ItemHead
        meta={<>{r.binder}, edition {r.edition}</>}
        title={`Leaf ${r.leaf}`}
        actions={<>
        {r.label && (
          <Button type="primary" onClick={() => navigate(readerUrl(code, r.label!, r.version, r.source_page))}>
            Open this page
          </Button>
        )}
        <Button onClick={() => onShowInMap(r)}>
          Show in leaf map
        </Button>
        {claimIds(r.claim_uses).map((id) => (
          <Button key={id} onClick={() => navigate(`/c/${code}/claims/${encodeURIComponent(id)}`)}>
            Open claim {id}
          </Button>
        ))}
        </>}
      />
      <PanelSection title="Where it is and what it is">
      <PropertyList>
        <Prop label="Location">
          <span className="mono">{location(r)}</span>
        </Prop>
        <Prop label="Edition">
          <RefLink to={binderLookupUrl(code, "", r.edition_id)} title="Show this edition">
            <span className="num">{r.edition}</span>
          </RefLink>{" "}
          <EditionState plain frozen={r.frozen} />
        </Prop>
        <Prop label="Printed label">{r.printed_label ? <span className="mono">{r.printed_label}</span> : null}</Prop>
        <Prop label="Type">{LEAF_KIND_LABEL[r.leaf_kind]}</Prop>
        {r.label && (
          <Prop label="Source">
            <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
              <span className="mono">
                {r.label}
                {r.version ? ` v${r.version}` : ""}
              </span>
            </RefLink>
          </Prop>
        )}
        {(r.alias || r.aliases.length > 0) && (
          <Prop label="Case labels">
            <span className="mono">
              {[r.alias, ...r.aliases.filter((a) => a !== r.alias)].filter(Boolean).map((a, i) => (
                <span key={a}>
                  {i > 0 && ", "}
                  {r.label ? (
                    <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
                      {a}
                    </RefLink>
                  ) : (
                    a
                  )}
                </span>
              ))}
            </span>
          </Prop>
        )}
        {r.title && (
          <Prop label="Document">
            {r.label ? (
              <RefLink to={evidenceUrl(code, r.label)} title="Open the evidence details">
                {r.title}
              </RefLink>
            ) : (
              r.title
            )}
          </Prop>
        )}
        <Prop label="PDF page">
          {r.source_page != null && r.label ? (
            <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
              <span className="mono">{r.source_page}</span>
            </RefLink>
          ) : r.source_page != null ? (
            <span className="mono">{r.source_page}</span>
          ) : null}
        </Prop>
        {r.interpretation && <Prop label="Matched as">{INTERPRETATION_LABEL[r.interpretation]}</Prop>}
        {r.passage && <Prop label="Passage">Cited passage</Prop>}
        {r.note && <Prop label="Note">{r.note}</Prop>}
      </PropertyList>
      </PanelSection>
    </>
  );
}
