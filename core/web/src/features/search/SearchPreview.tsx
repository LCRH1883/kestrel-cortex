import { ReadOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLocationUrl, binderLookupUrl, claimUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { connectionQuery } from "../links/ManageLinks";
import { RecordLinks } from "../links/RecordLinks";
import { Highlighted } from "./Highlighted";
import { ResultRef, resultTitle } from "./SearchHit";
import { getBlockText, type SearchResult } from "./searchApi";
import { foundAgain } from "./searchKinds";
import { SOURCE_STATE_HINT, binderText, isQuote, kindLabel, matchText, openLabel, placeText, resultSource } from "./searchWords";

/** Right panel: the chosen result's passage, where it is, why it was found, and what it is linked to. */
export function SearchPreview({ code, r }: { code: string; r: SearchResult }) {
  const navigate = useNavigate();
  const blockId = r.kind === "evidence_passage" ? r.locator?.block_id : undefined;
  const fullBlock = useQuery({
    queryKey: ["blockText", code, blockId],
    queryFn: () => getBlockText(code, blockId!),
    enabled: blockId != null,
    staleTime: 60_000,
  });
  const source = resultSource(r, code);
  const fullText = fullBlock.data?.text;
  const { start, end } = r.locator ?? {};
  const fullRanges: [number, number][] = !fullText ? []
    : start != null && end != null && end > start ? [[start, end]] : foundAgain(fullText, r.excerpt, r.highlights);
  const where = [r.version != null ? `Version ${r.version}` : null, placeText(r), r.origin_label].filter(Boolean).join(", ");
  return (
    <div className="srch-preview">
      <ItemHead
        label={<ResultRef code={code} r={r} />}
        meta={<>{placeText(r)} {source && <RecordLinks code={code} source={source} />}</>}
        title={resultTitle(r)}
        actions={
          <Button type="primary" icon={<ReadOutlined />} onClick={() => navigate(r.url)}>
            {openLabel(r)}
          </Button>
        }
      />
      {(fullText || r.excerpt) && (
        <PanelSection title={isQuote(r) ? "The passage" : "What was found"}>
          <div className={isQuote(r) ? "srch-passage quote-like" : "srch-passage"}>
            {fullText ? <Highlighted text={fullText} ranges={fullRanges} /> : <Highlighted text={r.excerpt} ranges={r.highlights} />}
          </div>
        </PanelSection>
      )}
      <PanelSection title="About this result">
        <PropertyList>
          <Prop label="Kind">{kindLabel(r.kind)}</Prop>
          {where && <Prop label="Where">{where}</Prop>}
          {r.kind === "evidence_passage" && <Prop label="Binder"><Binders code={code} r={r} /></Prop>}
          {!!r.aliases?.length && (
            <Prop label="Case labels">
              {r.aliases.map((a, i) => (
                <span key={`${a}-${i}`}>
                  {i > 0 && ", "}
                  <RefLink to={binderLookupUrl(code, a)} title="Look up this case label in the binders">{a}</RefLink>
                </span>
              ))}
            </Prop>
          )}
          {r.interpretation && <Prop label="Matched as">{r.interpretation}</Prop>}
          {r.pleaded_at && <Prop label="Pleaded at">{r.pleaded_at}</Prop>}
          {r.claim_local_id && (
            <Prop label="Claim"><RefLink to={claimUrl(code, r.claim_local_id)} title="Open the claim">{r.claim_local_id}</RefLink></Prop>
          )}
          {r.is_current === false && <Prop label="State">Superseded</Prop>}
          {r.kind === "draft" && <DraftProps r={r} />}
          {r.filter_note && <Prop label="Why">{r.filter_note}</Prop>}
          <Prop label="Match">{matchText(r.match) || null}</Prop>
        </PropertyList>
      </PanelSection>
      {source && <LinkedTo code={code} source={source} />}
    </div>
  );
}

function Binders({ code, r }: { code: string; r: SearchResult }) {
  if (!r.binder_locations?.length) return <span className="muted">Not in a binder</span>;
  return r.binder_locations.map((b, i) => (
    <div key={i}>
      <RefLink
        to={binderLocationUrl(code, { edition: b.edition, volume: b.volume, tab: b.tab, leaf: b.leaf })}
        title="Open this binder location"
      >
        {binderText(b)}
      </RefLink>
      {!b.passage && <span className="muted"> · page only</span>}
    </div>
  ));
}

function DraftProps({ r }: { r: SearchResult }) {
  return (
    <>
      <Prop label="Revision">{r.head_revision}{r.format === "docx" ? ", Word" : ""}, private</Prop>
      <Prop label="Quotations">
        {r.source_state ? (
          <span title={SOURCE_STATE_HINT[r.source_state]}>
            <span className={`dot ${r.source_state === "source-linked" ? "ok" : "warn"}`} />{" "}
            {r.source_state === "source-linked" ? "Word for word from the source" : "Changed since they were copied"}
            {r.link_count ? ` · ${r.link_count} link${r.link_count === 1 ? "" : "s"}` : ""}
          </span>
        ) : (
          <span className="muted">Own text</span>
        )}
      </Prop>
    </>
  );
}

/** Links listed before "Show all". */
const FEW = 8;

/** The records this result is linked to; adding or removing links stays under the link button at the top. */
function LinkedTo({ code, source }: { code: string; source: string }) {
  const { data } = useQuery(connectionQuery(code, source));
  const [all, setAll] = useState(false);
  if (!data?.links.length) return null;
  return (
    <PanelSection title="Linked to" count={data.links.length}>
      <ul className="srch-links">
        {(all ? data.links : data.links.slice(0, FEW)).map((d) => (
          <li key={d.url}>
            <RefLink to={d.url}>{d.title || "Open record"}</RefLink>
            <span className="muted"> {d.reference ?? d.group}</span>
          </li>
        ))}
      </ul>
      {!all && data.links.length > FEW && <Button type="link" size="small" onClick={() => setAll(true)}>Show all {data.links.length}</Button>}
    </PanelSection>
  );
}
