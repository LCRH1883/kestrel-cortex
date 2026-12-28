import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { useNavigate } from "react-router-dom";
import type { EvidenceDetail } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { readerHref, sourceUses, targetHref, targetTitle, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { ExhibitLinks, useExhibitAbout } from "../chats/exhibits/ExhibitLinks";
import { pageOf, passageLine } from "../reader/ReaderLists";
import { usePassageMenu } from "../reader/readerMenus";
import type { DetailQuery } from "./evidenceDetail";
import { DetailState, EvidenceHead, latestVersion } from "./EvidenceHead";
import { PlacesGroup, placeRows } from "./EvidenceOverview";
import { FilingHistory } from "./FilingHistory";
import { useItemUses, usedIn, withoutPassage } from "./itemUses";
import { canRead, readerLink } from "./kinds";
import { DirectionDot } from "./StatusDot";

/** Where the item matters: every record that uses it, exhibits made from it and its filing history. */
export function EvidenceUsesTab({ code, label, detail }: { code: string; label: string; detail: DetailQuery }) {
  const item = detail.data;
  if (!item || detail.isError) return <DetailState code={code} label={label} detail={detail} />;
  return <Uses key={item.label} code={code} item={item} />;
}

function Uses({ code, item }: { code: string; item: EvidenceDetail }) {
  // Court documents and correspondence have their own screens; here only their linked passages are listed.
  const places = useItemUses(code, item.label, !item.area);
  return (
    <>
      <EvidenceHead code={code} item={item} used={usedIn(places.data)} />
      <Places code={code} item={item} places={places} />
      <ExhibitLinks code={code} label={item.label} />
      <FilingHistory code={code} item={item} />
    </>
  );
}

function Failed({ title, retry, warning }: { title: string; retry: () => void; warning?: boolean }) {
  return (
    <div className="pad">
      <Alert type={warning ? "warning" : "error"} showIcon title={title} action={<Button size="small" onClick={retry}>Retry</Button>} />
    </div>
  );
}

function Places({ code, item, places }: { code: string; item: EvidenceDetail; places: ReturnType<typeof useItemUses> }) {
  // Passage links include earlier versions, even if a replacement could not carry a passage over.
  const passages = useQuery({ queryKey: ["uses", code, item.label, "all"], queryFn: () => sourceUses(code, item.label) });
  const copies = useExhibitAbout(code, item.label);
  if (passages.isPending || (places.isPending && !item.area)) return <div className="pad"><Skeleton active /></div>;

  const linked = passages.data ?? [];
  const groups = places.data?.groups ?? [];
  const claims = groups.find((g) => g.group === "claims");
  const plain = withoutPassage(claims?.links ?? [], linked.map((u) => targetHref(code, u)));
  const claimRows = [
    ...linked.map((u) => ({ key: `passage ${u.id}`, row: <Passage code={code} use={u} /> })),
    ...placeRows(plain),
  ];
  const failed = passages.isError || places.isError || places.data?.incomplete;
  const latest = latestVersion(item);
  return (
    <>
      {passages.isError && <Failed title={passages.error.message} retry={() => void passages.refetch()} />}
      {places.isError && <Failed title="Couldn’t load connected records." retry={() => void places.refetch()} />}
      {places.data?.incomplete && !places.isError
        && <Failed warning title="Some places could not be checked." retry={() => void places.refetch()} />}
      {claimRows.length > 0 && (
        <PlacesGroup heading={claims?.heading ?? "Claims and facts"} rows={claimRows}
          count={claims?.links.length ?? new Set(linked.map((u) => u.target)).size} />
      )}
      {groups.filter((g) => g !== claims).map((g) => (
        <PlacesGroup key={g.group} heading={g.heading} count={g.links.length} rows={placeRows(g.links)} />
      ))}
      {!failed && !claimRows.length && !groups.length && !copies.data?.copies.length && (
        <div className="pad">
          <p className="note">Not used anywhere yet.</p>
          {latest && canRead(latest) && (
            <RefLink to={readerLink(code, item.label, latest)}>Open {item.label} to select a passage</RefLink>
          )}
        </div>
      )}
    </>
  );
}

/** A passage and what it bears on. The right-click menu can unlink it. */
function Passage({ code, use: u }: { code: string; use: EvidenceUse }) {
  const navigate = useNavigate();
  const passageMenu = usePassageMenu(code);
  return (
    <ContextMenu className="ev-use" label={`Actions for passage linked to ${u.target}`} items={() => passageMenu([u])}>
      <div className="ev-use-line">
        <span className={`ev-direction ev-direction--${u.direction}`}><DirectionDot direction={u.direction} />{u.direction_label}</span>
        <RefLink className="ev-use-title" to={targetHref(code, u)} title={`Open ${u.target}`}>
          <span className="mono">{u.target}</span> {targetTitle(u)}
        </RefLink>
      </div>
      <button type="button" className="ev-use-quote" aria-label={`Open passage linked to ${u.target} in the reader`}
        onClick={() => navigate(`${readerHref(code, u.label, u.version, u.page_start, u.anchor_id)}${u.claim ? `&claim=${encodeURIComponent(u.claim)}` : ""}`)}>
        {passageLine(u) || "Open the passage"}
        <span className="ev-use-page">Version {u.version}{pageOf(u) ? ` · ${pageOf(u)}` : ""}</span>
      </button>
    </ContextMenu>
  );
}
