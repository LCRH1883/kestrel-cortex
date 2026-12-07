import { CloudDownloadOutlined, ExportOutlined, FileTextOutlined, SyncOutlined, UploadOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Segmented, Select, Skeleton } from "antd";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, newTabItem, tidy, useMenuKit } from "../claims/menuKit";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import "../authorities/authorities.css";
import { getSettings, setEnabled } from "../authorities/research/types";
import {
  existingId,
  getCatalogue,
  importProvincial,
  JURISDICTIONS,
  jurisdictionInfo,
  refreshCatalogue,
  refreshInstrument,
  sourceLabel,
  uploadSavedPage,
  type CatalogueRow,
  type ImportedInstrument,
  type InstrumentProvenance,
  type Jurisdiction,
  type Province,
} from "./api";

/*
 * Step 7: provincial legislation, law by law. Ontario's list of laws is downloaded on request and kept (browse offline);
 * British Columbia and Alberta are a live A2AJ name search. Only the law the user clicks is downloaded.
 */

const LEGISLATION_KEYS = ["legislation-instruments", "legislation-instrument", "legislation-section", "legislation-search", "legislation-context", "legislation-status"];

export const instrumentHref = (code: string, id: number, jur?: string) =>
  `/c/${code}/legislation?${new URLSearchParams({ ...(jur ? { jur } : {}), inst: String(id) })}`;

const day = (s?: string | null) => (s ? s.slice(0, 10) : "");

/** "ON Ontario" — the jurisdiction as code and name (the code is never shown alone). */
export function JurisdictionTag({ jur, nameToo = true }: { jur?: string | null; nameToo?: boolean }) {
  const j = jurisdictionInfo(jur);
  return (
    <span className="lg-jur" title={j.name}>
      <span className="mono lg-jur-code">{j.code}</span>
      {nameToo && <> {j.name}</>}
    </span>
  );
}

/** Top of the left panel: which jurisdiction the list shows (URL ?jur=). */
export function JurisdictionSwitch({ value, onChange }: { value: Jurisdiction; onChange: (j: Jurisdiction) => void }) {
  return (
    <div className="lg-jur-switch">
      <div className="lg-jur-now">
        Jurisdiction: <strong>{jurisdictionInfo(value).name}</strong>
      </div>
      <Segmented
        size="small"
        block
        aria-label="Jurisdiction"
        value={value}
        onChange={(v) => onChange(v as Jurisdiction)}
        options={JURISDICTIONS.map((j) => ({
          value: j.value,
          label: (
            <span title={j.name} aria-label={j.name}>
              {j.code}
            </span>
          ),
        }))}
      />
    </div>
  );
}

/** Search filter: All or one jurisdiction. */
export function JurisdictionFilter({ value, onChange }: { value?: Jurisdiction; onChange: (j?: Jurisdiction) => void }) {
  return (
    <Select
      size="small"
      aria-label="Jurisdiction to search"
      style={{ width: "100%", marginTop: 6 }}
      value={value ?? "all"}
      onChange={(v) => onChange(v === "all" ? undefined : (v as Jurisdiction))}
      options={[
        { value: "all", label: "All jurisdictions" },
        ...JURISDICTIONS.map((j) => ({ value: j.value, label: `${j.code} · ${j.name}` })),
      ]}
    />
  );
}

// ---------------------------------------------------------------- import (one law, user-clicked)

export type ImportOutcome =
  | { kind: "ok"; instrument: ImportedInstrument; refreshed?: boolean }
  | { kind: "exists"; id?: number; message: string }
  | { kind: "disabled"; message: string }
  | { kind: "error"; message: string };

/** Plain-language outcome of an import, refresh or upload failure. */
export function failureOutcome(e: unknown, what = "the law"): ImportOutcome {
  if (e instanceof ApiError) {
    if (e.status === 403 && e.data?.code === "research_disabled")
      return { kind: "disabled", message: "This needs case-law search (A2AJ), which is turned off." };
    if (e.status === 409) return { kind: "exists", id: existingId(e.data), message: e.message || "Already imported." };
    if (e.status === 502 || e.status === 504)
      return {
        kind: "error",
        message: `The source didn't answer properly (it may be busy or offline), so ${what} was not imported. ${e.message && e.message !== "Bad Gateway" ? e.message : "Try again later."}`,
      };
    if (e.status === 413) return { kind: "error", message: "The file is too large (the limit is 20 MB)." };
    return { kind: "error", message: e.message };
  }
  if (e instanceof TypeError) return { kind: "error", message: "Could not reach the app server. Check your connection and try again." };
  return { kind: "error", message: e instanceof Error ? e.message : String(e) };
}

const outcomeText = (o: ImportOutcome) => ("message" in o ? o.message : "");

/** What the server said about how the law was imported; for A2AJ plain text, says so whatever the server wrote. */
function importNote(i: ImportedInstrument): string {
  const note = i.message || i.detail || "";
  if (i.structured === false && i.jurisdiction === "bc" && i.source === "a2aj" && !/a2aj/i.test(note))
    return "BC Laws was unavailable — imported unofficial text from A2AJ; sections were split automatically.";
  if (i.structured === false && !/split/i.test(note))
    return `${note ? `${note} ` : ""}Sections were split automatically — check them against the official text.`;
  return note;
}

/** The result line under an import: a shaped mark and words, with a link to the law. */
export function OutcomeLine({ code, outcome, onTurnOn }: { code: string; outcome: ImportOutcome; onTurnOn?: () => void }) {
  let mark: string;
  let body: ReactNode;
  switch (outcome.kind) {
    case "ok": {
      const i = outcome.instrument;
      const note = importNote(i);
      mark = i.structured === false ? "warn" : "ok";
      body = (
        <>
          {outcome.refreshed ? "Refreshed " : "Imported "}
          <RefLink to={instrumentHref(code, i.id, i.jurisdiction)}>{i.short_title || i.citation || i.code}</RefLink>
          {i.section_count ? ` (${i.section_count.toLocaleString()} sections)` : ""}.{note && <> {note}</>}
        </>
      );
      break;
    }
    case "exists":
      mark = "m-ring";
      body = (
        <>
          Already imported{" "}
          {outcome.id ? <RefLink to={instrumentHref(code, outcome.id)}>— open it</RefLink> : null}. Use “Refresh from source” in the
          reader to fetch it again.
        </>
      );
      break;
    case "disabled":
      mark = "warn";
      body = (
        <>
          {outcome.message}{" "}
          {onTurnOn && (
            <Button size="small" type="link" className="lg-inline-btn" onClick={onTurnOn}>
              Turn on case-law search
            </Button>
          )}
        </>
      );
      break;
    default:
      mark = "error";
      body = <>Not imported: {outcome.message}</>;
  }
  return (
    <div className="lg-outcome" role="status" aria-live="polite">
      <span className={`dot ${mark}`} aria-hidden />
      <span>{body}</span>
    </div>
  );
}

function useInvalidateLegislation() {
  const qc = useQueryClient();
  return () => {
    for (const k of LEGISLATION_KEYS) qc.invalidateQueries({ queryKey: [k] });
    qc.invalidateQueries({ queryKey: ["legislation-catalogue"] });
  };
}

/** Case-law search (A2AJ) settings, shared with Authorities › Find case law. */
export function useResearchSwitch() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["research-settings"], queryFn: getSettings, staleTime: 60_000, retry: false });
  const toggle = useMutation({
    mutationFn: setEnabled,
    onSuccess: (s) => {
      qc.setQueryData(["research-settings"], s);
      qc.resetQueries({ queryKey: ["legislation-catalogue"] });
    },
  });
  return { settings, enabled: !!settings.data?.a2aj_enabled, turnOn: () => toggle.mutate(true), turning: toggle.isPending, toggleError: toggle.error };
}

// ---------------------------------------------------------------- catalogue (centre)

const PROVINCE_SOURCE: Record<Province, { site: string; url: string }> = {
  on: { site: "ontario.ca/laws", url: "https://www.ontario.ca/laws" },
  bc: { site: "bclaws.gov.bc.ca", url: "https://www.bclaws.gov.bc.ca/" },
  ab: { site: "kings-printer.alberta.ca", url: "https://kings-printer.alberta.ca/" },
};

export function Catalogue({
  code,
  jur,
  params,
  update,
  onUpload,
}: {
  code: string;
  jur: Province;
  params: URLSearchParams;
  update: (next: Record<string, string | number | undefined>, replace?: boolean) => void;
  onUpload: () => void;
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

  return (
    <>
      <Toolbar>
        <h1 className="au-title">
          {j.name} {ck === "regulation" ? "regulations" : ck === "act" ? "Acts" : "laws"}
        </h1>
        <span
          className="muted u5-tb-fill"
          title={live ? "Live search of A2AJ — only the law you import is downloaded" : "List kept on this computer — browse offline"}
        >
          <span className="mono">{j.code}</span> ·{" "}
          {live ? "live search of A2AJ — only the law you import is downloaded" : "list kept on this computer — browse offline"}
        </span>
        {!live && (
          <>
            <span className="lg-small" title="When the list of Ontario laws was last downloaded">
              {refreshedAt ? <>Refreshed <span className="num">{day(refreshedAt)}</span></> : "Not downloaded yet"}
            </span>
            <Button size="small" icon={<SyncOutlined />} loading={refresh.isPending} onClick={() => refresh.mutate()}>
              Refresh list from ontario.ca
            </Button>
          </>
        )}
      </Toolbar>
      <div className="au-scroll">
        <div className="lg-cat-head">
          <Input.Search
            key={`${jur}-${cq}`}
            allowClear
            size="small"
            aria-label={`Search ${j.name} laws by title or citation`}
            placeholder={jur === "on" ? "Title or citation, e.g. Limitations Act, R.R.O. 1990, Reg. 194" : "Title or citation, e.g. Limitation Act"}
            defaultValue={cq}
            onSearch={(v) => update({ cq: v.trim() || undefined, cp: undefined }, true)}
          />
          <Segmented
            size="small"
            aria-label="Acts or regulations"
            value={ck || "all"}
            onChange={(v) => update({ ck: v === "all" ? undefined : String(v), cp: undefined }, true)}
            options={[
              { value: "all", label: "All" },
              { value: "act", label: "Acts" },
              { value: "regulation", label: "Regulations" },
            ]}
          />
        </div>

        <div className="lg-cat-explain lg-small">
          {jur === "on" && (
            <p>
              The list comes from ontario.ca's two lists of current statutes and regulations (about 3,000 entries), downloaded only
              when you click “Refresh list”. Importing a law fetches that one law from ontario.ca.
            </p>
          )}
          {live && (
            <p>
              This list is a live search of A2AJ (Access to Algorithmic Justice), which holds {j.name}'s laws. It needs case-law
              search turned on; only the title you type is sent. Only the law you click “Import” on is downloaded.
              {jur === "bc" && " Imports come from BC Laws when it is available, otherwise from A2AJ's unofficial text."}
              {jur === "ab" &&
                " Alberta's King's Printer site does not allow automated downloads, so imports use A2AJ's unofficial text — or import a page you saved yourself."}
            </p>
          )}
          {live && research.settings.data && !research.enabled && (
            <p className="lg-outcome">
              <span className="dot warn" aria-hidden />
              <span>
                Case-law search is off, so {j.name}'s list can't be searched.{" "}
                <Button size="small" type="link" className="lg-inline-btn" loading={research.turning} onClick={research.turnOn}>
                  Turn on case-law search
                </Button>{" "}
                (the same switch as Authorities › Find case law).
              </span>
            </p>
          )}
          <p>
            Can't find a law, or the source is down?{" "}
            <Button size="small" type="link" className="lg-inline-btn" icon={<UploadOutlined />} onClick={onUpload}>
              Import a saved page
            </Button>
          </p>
        </div>

        {refreshNote && <OutcomeLine code={code} outcome={refreshNote} />}
        {outcome && <OutcomeLine code={code} outcome={outcome} onTurnOn={research.turnOn} />}

        {live && !cq ? (
          research.enabled ? (
            <p className="u5-hint" style={{ padding: "8px 16px" }}>
              Type a title or citation above to search {j.name}'s laws.
            </p>
          ) : null
        ) : cat.isPending && canQuery ? (
          <div style={{ padding: 16 }}>
            <Skeleton active />
          </div>
        ) : disabled ? (
          <OutcomeLine code={code} outcome={failureOutcome(cat.error)} onTurnOn={research.turnOn} />
        ) : cat.isError ? (
          <div style={{ padding: 16 }}>
            <Alert type="error" title="Could not load the list" description={outcomeText(failureOutcome(cat.error, "the list"))} />
          </div>
        ) : cat.data && cat.data.results.length === 0 ? (
          <p className="u5-hint" style={{ padding: "8px 16px" }}>
            {jur === "on" && !cq && !refreshedAt
              ? "The list of Ontario laws hasn't been downloaded yet. Use “Refresh list from ontario.ca” above (once; afterwards it works offline)."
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
                    <span className="lg-sr-only">Import</span>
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
                    <td className="num">{r.currency_date ? day(r.currency_date) : <span className="muted">—</span>}</td>
                    <td className="lg-cat-act">
                      {r.imported_instrument_id ? (
                        <span className="u5-flag">
                          <span className="dot ok" aria-hidden />
                          <RefLink to={instrumentHref(code, r.imported_instrument_id, jur)}>Imported</RefLink>
                        </span>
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
              <div className="lg-pager">
                <Button size="small" type="text" disabled={cat.data.page <= 1} onClick={() => update({ cp: cat.data!.page - 1 > 1 ? cat.data!.page - 1 : undefined })}>
                  Previous
                </Button>
                <span className="num muted">
                  {cat.data.page} / {cat.data.pages}
                </span>
                <Button size="small" type="text" disabled={cat.data.page >= cat.data.pages} onClick={() => update({ cp: cat.data!.page + 1 })}>
                  Next
                </Button>
              </div>
            )}
          </>
        ) : null}
        <p className="lg-small" style={{ padding: "8px 16px" }}>
          Official site:{" "}
          <a href={PROVINCE_SOURCE[jur].url} target="_blank" rel="noopener noreferrer">
            {PROVINCE_SOURCE[jur].site}
          </a>
          . Imported copies are not official versions.
        </p>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- import a saved page (right panel)

const ACCEPT = ".html,.htm,.xml";
const MAX_BYTES = 20 * 1024 * 1024;

export function UploadSavedPage({ code, defaultJurisdiction }: { code: string; defaultJurisdiction: Jurisdiction }) {
  const invalidate = useInvalidateLegislation();
  const [jur, setJur] = useState<Jurisdiction>(defaultJurisdiction === "ca" ? "ab" : defaultJurisdiction);
  const [kind, setKind] = useState<"act" | "regulation">("act");
  const [title, setTitle] = useState("");
  const [citation, setCitation] = useState("");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);
  const [outcome, setOutcome] = useState<ImportOutcome | null>(null);

  const tooBig = !!file && file.size > MAX_BYTES;
  const badType = !!file && !/\.(html?|xml)$/i.test(file.name);
  const urlOk = !url || /^https?:\/\//i.test(url.trim());
  const ready = !!file && !tooBig && !badType && !!title.trim() && !!citation.trim() && urlOk;

  const up = useMutation({
    mutationFn: () => uploadSavedPage({ jurisdiction: jur, kind, title: title.trim(), citation: citation.trim(), official_url: url.trim(), file: file! }),
    onMutate: () => setOutcome(null),
    onSuccess: (i) => {
      setOutcome({ kind: "ok", instrument: i });
      setTitle("");
      setCitation("");
      setUrl("");
      setFile(null);
      setFileKey((n) => n + 1);
      invalidate();
    },
    onError: (e) => setOutcome(failureOutcome(e, "the page")),
  });

  return (
    <PanelSection title="Import a saved page">
      <div className="lg-upload">
        <p className="lg-small" style={{ marginTop: 0 }}>
          For Alberta, and for any law the sources can't provide. Open the law on the official site, save the page as HTML
          (in your browser: File › Save Page As…, “Web Page, HTML only”), then choose it here. Ontario and BC Laws pages are read
          section by section; other pages are split into sections automatically.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) up.mutate();
          }}
        >
          <label className="lg-field">
            <span>Jurisdiction</span>
            <Select
              size="small"
              value={jur}
              onChange={(v) => setJur(v)}
              options={JURISDICTIONS.map((j) => ({ value: j.value, label: `${j.code} · ${j.name}` }))}
            />
          </label>
          <label className="lg-field">
            <span>Kind</span>
            <Segmented
              size="small"
              value={kind}
              onChange={(v) => setKind(v as "act" | "regulation")}
              options={[
                { value: "act", label: "Act" },
                { value: "regulation", label: "Regulation" },
              ]}
            />
          </label>
          <label className="lg-field">
            <span>Title</span>
            <Input size="small" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Limitations Act" />
          </label>
          <label className="lg-field">
            <span>Citation</span>
            <Input size="small" value={citation} onChange={(e) => setCitation(e.target.value)} placeholder="SA 1996, c L-12" />
          </label>
          <label className="lg-field">
            <span>Official URL</span>
            <Input
              size="small"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://…"
              status={urlOk ? undefined : "error"}
            />
          </label>
          {!urlOk && <p className="lg-small lg-field-error">The address must start with https:// or http://.</p>}
          <label className="lg-field">
            <span>File</span>
            <input key={fileKey} type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          {tooBig && <p className="lg-small lg-field-error">The file is larger than 20 MB.</p>}
          {badType && <p className="lg-small lg-field-error">Choose a saved page (.html, .htm or .xml).</p>}
          <div className="u5-form-actions">
            <Button size="small" type="primary" htmlType="submit" icon={<UploadOutlined />} disabled={!ready} loading={up.isPending}>
              {up.isPending ? "Importing…" : "Import page"}
            </Button>
          </div>
        </form>
        {outcome && <OutcomeLine code={code} outcome={outcome} />}
      </div>
    </PanelSection>
  );
}

// ---------------------------------------------------------------- reader additions

/** Reader header facts: jurisdiction, "Not an official version", currency date, source, refresh. */
export function ProvenanceBar({ code, id, p }: { code: string; id?: number; p: InstrumentProvenance }) {
  const invalidate = useInvalidateLegislation();
  const [outcome, setOutcome] = useState<ImportOutcome | null>(null);
  const research = useResearchSwitch();
  const refresh = useMutation({
    mutationFn: () => refreshInstrument(id!),
    onMutate: () => setOutcome(null),
    onSuccess: (i) => {
      setOutcome({ kind: "ok", instrument: i, refreshed: true });
      invalidate();
    },
    onError: (e) => setOutcome(failureOutcome(e)),
  });
  const canRefresh = !!id && !!p.source && p.source !== "user_file" && p.source !== "justice_xml";
  return (
    <>
      <div className="lg-prov-bar">
        <JurisdictionTag jur={p.jurisdiction ?? "ca"} />
        <span className="u5-flag" title="This copy is for reference; rely on the official version in court.">
          <span className="dot m-ring" aria-hidden />
          Not an official version
        </span>
        {p.currency_date && (
          <span>
            Current to <span className="num">{day(p.currency_date)}</span>
          </span>
        )}
        {p.source && <span className="muted">Source: {sourceLabel(p.source)}</span>}
        {p.fetched_at && (
          <span className="muted">
            fetched <span className="num">{day(p.fetched_at)}</span>
          </span>
        )}
        {canRefresh && (
          <Button size="small" type="text" icon={<SyncOutlined />} loading={refresh.isPending} onClick={() => refresh.mutate()}>
            {refresh.isPending ? "Refreshing…" : "Refresh from source"}
          </Button>
        )}
      </div>
      {p.structured === false && (
        <div className="lg-split-note" role="note">
          <span className="dot warn" aria-hidden />
          <span>
            <strong>Sections split automatically</strong> — check against the official text.
          </span>
        </div>
      )}
      {outcome && <OutcomeLine code={code} outcome={outcome} onTurnOn={research.turnOn} />}
    </>
  );
}

/** The instrument's licence statement, collapsible, at the foot of the reader. */
export function LicenceFooter({ p, officialUrl, children }: { p: InstrumentProvenance; officialUrl?: string; children?: ReactNode }) {
  const provincial = !!p.jurisdiction && p.jurisdiction !== "ca";
  if (!provincial) return <>{children}</>;
  const j = jurisdictionInfo(p.jurisdiction);
  return (
    <details className="lg-licence">
      <summary>
        Licence and source · {j.name} · not an official version
      </summary>
      <p>{p.licence_note || `Reproduced from the ${j.name} King's Printer text. This is not an official version.`}</p>
      <p>
        {p.source && <>Source: {sourceLabel(p.source)}. </>}
        {officialUrl && (
          <a href={officialUrl} target="_blank" rel="noopener noreferrer">
            Official version <ExportOutlined aria-hidden />
          </a>
        )}
      </p>
    </details>
  );
}
