import { CloudDownloadOutlined, ExportOutlined, FileTextOutlined, SyncOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Skeleton } from "antd";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { copyItem, newTabItem, tidy, useMenuKit } from "../claims/menuKit";
import { getCatalogue, importProvincial, jurisdictionInfo, refreshCatalogue, type CatalogueRow, type Province } from "./api";
import { KINDS, Pager } from "./lawParts";
import {
  failureOutcome,
  instrumentHref,
  OutcomeLine,
  outcomeText,
  useInvalidateLegislation,
  useResearchSwitch,
  type ImportOutcome,
} from "./provincialImport";

/*
 * A province's laws, in the centre while none is open. Ontario's list is downloaded on request and kept (browse offline);
 * British Columbia and Alberta are a live A2AJ name search.
 */

const PROVINCE_SOURCE: Record<Province, { site: string; url: string }> = {
  on: { site: "ontario.ca/laws", url: "https://www.ontario.ca/laws" },
  bc: { site: "bclaws.gov.bc.ca", url: "https://www.bclaws.gov.bc.ca/" },
  ab: { site: "kings-printer.alberta.ca", url: "https://kings-printer.alberta.ca/" },
};

export function ProvincialCatalogue({
  code,
  jur,
  params,
  update,
  onUpload,
  more,
}: {
  code: string;
  jur: Province;
  params: URLSearchParams;
  update: (next: Record<string, string | number | undefined>, replace?: boolean) => void;
  onUpload: () => void;
  /** The page's ⋯ menu. */
  more: ReactNode;
}) {
  const cq = params.get("cq") ?? "";
  const ck = params.get("ck") ?? "";
  const cp = Number(params.get("cp")) || 1;
  const j = jurisdictionInfo(jur);
  const live = jur !== "on";
  const research = useResearchSwitch();
  const invalidate = useInvalidateLegislation();
  const [outcome, setOutcome] = useState<ImportOutcome | null>(null);
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const [refreshNote, setRefreshNote] = useState<ImportOutcome | null>(null);

  // BC/AB: a live A2AJ search — only when the user has typed something and case-law search is on.
  const canQuery = live ? research.enabled && !!cq : true;
  const cat = useQuery({
    queryKey: ["legislation-catalogue", jur, cq, ck, cp],
    queryFn: () => getCatalogue(jur, cq, ck, cp),
    enabled: canQuery,
    retry: false,
    staleTime: live ? 5 * 60_000 : 0,
  });

  const imp = useMutation({
    mutationFn: (r: CatalogueRow) => importProvincial(live ? { jurisdiction: jur, citation: r.citation, ref: r.ref || undefined } : { jurisdiction: jur, ref: r.ref }),
    onMutate: () => setOutcome(null),
    onSuccess: (i) => {
      setOutcome({ kind: "ok", instrument: i });
      invalidate();
    },
    onError: (e) => {
      const o = failureOutcome(e);
      setOutcome(o);
      if (o.kind === "exists") invalidate();
    },
  });

  const refresh = useMutation({
    mutationFn: () => refreshCatalogue(jur),
    onMutate: () => setRefreshNote(null),
    onSuccess: () => invalidate(),
    onError: (e) => setRefreshNote(failureOutcome(e, "the list")),
  });

  const disabled = cat.error && failureOutcome(cat.error).kind === "disabled";
  const refreshedAt = cat.data?.refreshed_at ?? refresh.data?.refreshed_at;
  const pending = imp.isPending ? imp.variables : undefined;

  const refreshButton = (
    <Button type={cat.isSuccess && !refreshedAt ? "primary" : "default"} icon={<SyncOutlined />} loading={refresh.isPending} onClick={() => refresh.mutate()}>
      Refresh list from ontario.ca
    </Button>
  );

  return (
    <>
      <PageHeader
        title={`${j.name} ${ck === "regulation" ? "regulations" : ck === "act" ? "Acts" : "laws"}`}
        sub={live ? "Live search of A2AJ" : refreshedAt ? `Kept on this computer · refreshed ${formatDate(refreshedAt)}` : cat.isPending ? undefined : "Not downloaded yet"}
        actions={<>{!live && refreshButton}{more}</>}
      />
      <div className="au-scroll">
        <div className="lg-cat-head">
          <Input.Search
            key={`${jur}-${cq}`}
            allowClear
            aria-label={`Search ${j.name} laws by title or citation`}
            placeholder="Title or citation"
            defaultValue={cq}
            onSearch={(v) => update({ cq: v.trim() || undefined, cp: undefined }, true)}
          />
          <PickMenu
            outlined
            label="Type"
            value={ck || "all"}
            onChange={(v) => update({ ck: v === "all" ? undefined : v, cp: undefined }, true)}
            options={KINDS}
          />
        </div>

        <div className="lg-cat-explain">
          <p>
            {live
              ? "Only the title you type is sent, and only the law you import is downloaded."
              : "Importing a law fetches that one law from ontario.ca."}{" "}
            Missing a law?{" "}
            <Button size="small" type="link" className="lg-inline-btn" onClick={onUpload}>
              Import a saved page
            </Button>
          </p>
          <details className="lg-more">
            <summary>Where this list comes from</summary>
            {jur === "on" && (
              <p>
                From ontario.ca's two lists of current statutes and regulations (about 3,000 entries), downloaded only when you
                click “Refresh list from ontario.ca”. Afterwards it works offline.
              </p>
            )}
            {live && (
              <p>
                A live search of A2AJ (Access to Algorithmic Justice), which holds {j.name}'s laws. It needs case-law search
                turned on.
                {jur === "bc" && " Imports come from BC Laws when it is available, otherwise from A2AJ's unofficial text."}
                {jur === "ab" &&
                  " Alberta's King's Printer site does not allow automated downloads, so imports use A2AJ's unofficial text. You can also import a page you saved yourself."}
              </p>
            )}
            <p>
              Official site:{" "}
              <a href={PROVINCE_SOURCE[jur].url} target="_blank" rel="noopener noreferrer">
                {PROVINCE_SOURCE[jur].site}
              </a>
              . Imported copies are not official versions.
            </p>
          </details>
          {live && research.settings.data && !research.enabled && (
            <Alert
              type="warning"
              showIcon
              title={`Case-law search is off, so ${j.name}'s list can't be searched.`}
              action={<Button size="small" loading={research.turning} onClick={research.turnOn}>Turn on case-law search</Button>}
            />
          )}
        </div>

        {refreshNote && <OutcomeLine code={code} outcome={refreshNote} />}
        {outcome && <OutcomeLine code={code} outcome={outcome} onTurnOn={research.turnOn} />}

        {live && !cq ? (
          research.enabled ? (
            <p className="lg-note">
              Type a title or citation above to search {j.name}'s laws.
            </p>
          ) : null
        ) : cat.isPending && canQuery ? (
          <div className="au-pad">
            <Skeleton active />
          </div>
        ) : disabled ? (
          <OutcomeLine code={code} outcome={failureOutcome(cat.error)} onTurnOn={research.turnOn} />
        ) : cat.isError ? (
          <div className="au-pad">
            <Alert type="error" title="Could not load the list" description={outcomeText(failureOutcome(cat.error, "the list"))} />
          </div>
        ) : cat.data && cat.data.results.length === 0 ? (
          <p className="lg-note">
            {jur === "on" && !cq && !refreshedAt
              ? "The list of Ontario laws hasn't been downloaded yet. Use “Refresh list from ontario.ca” once; afterwards it works offline."
              : cq
                ? `No ${j.name} law matches “${cq}”.`
                : "No laws in the list."}
          </p>
        ) : cat.data ? (
          <>
            {menu}
            <table className="lg-cat" aria-label={`${j.name} laws`}>
              <thead>
                <tr>
                  <th scope="col">Title</th>
                  <th scope="col">Citation</th>
                  <th scope="col">Current to</th>
                  <th scope="col">
                    <span className="sr-only">Import</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {cat.data.results.map((r) => (
                  <tr
                    key={`${r.kind}-${r.ref || r.citation}`}
                    {...bind(() => {
                      const open = r.imported_instrument_id ? instrumentHref(code, r.imported_instrument_id, jur) : null;
                      return tidy([
                        !!open && { key: "open", label: "Open the imported law", icon: <FileTextOutlined />, onSelect: () => navigate(open) },
                        !!open && newTabItem(kit, open),
                        !open && {
                          key: "import",
                          label: "Import",
                          icon: <CloudDownloadOutlined />,
                          disabled: imp.isPending,
                          onSelect: () => imp.mutate(r),
                        },
                        !!r.official_url && {
                          key: "official",
                          label: "Open official page",
                          icon: <ExportOutlined />,
                          onSelect: () => window.open(r.official_url, "_blank", "noopener,noreferrer"),
                        },
                        { type: "divider" },
                        copyItem(kit, "copy-title", "Copy title", r.title),
                        !!r.citation && copyItem(kit, "copy-citation", "Copy citation", r.citation),
                      ]);
                    })}
                  >
                    <td>
                      <div className="lg-cat-title">{r.title}</div>
                      <div className="lg-small">
                        {r.kind === "regulation" ? "Regulation" : "Act"}
                        {r.official_url && (
                          <>
                            {" · "}
                            <a href={r.official_url} target="_blank" rel="noopener noreferrer" title={r.official_url}>
                              Official page <ExportOutlined aria-hidden />
                            </a>
                          </>
                        )}
                      </div>
                    </td>
                    <td className="mono">{r.citation || <span className="muted" title="The province's id for this law">{r.ref}</span>}</td>
                    <td className="num">{formatDate(r.currency_date)}</td>
                    <td className="lg-cat-act">
                      {r.imported_instrument_id ? (
                        <StatusChip tone="ok">
                          <RefLink to={instrumentHref(code, r.imported_instrument_id, jur)}>Imported</RefLink>
                        </StatusChip>
                      ) : (
                        <Button
                          size="small"
                          icon={<CloudDownloadOutlined />}
                          loading={pending === r}
                          disabled={imp.isPending}
                          onClick={() => imp.mutate(r)}
                          aria-label={`Import ${r.title}`}
                        >
                          {pending === r ? "Importing…" : "Import"}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {cat.data.pages > 1 && (
              <Pager page={cat.data.page} pages={cat.data.pages} onPage={(n) => update({ cp: n > 1 ? n : undefined })} />
            )}
          </>
        ) : null}
      </div>
    </>
  );
}
