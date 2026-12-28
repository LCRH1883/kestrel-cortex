import { AiIcon, ArrowLeftOutlined, InfoCircleOutlined, StopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton, Switch } from "antd";
import { useEffect, useMemo, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import "./research.css";
import { isDisabled, setAiResearch, setEnabled } from "./types";
import { type Update, RESEARCH_KEYS, PRIVACY, GAP, AI_LIMITS, readSearch, useSettings, useSearch, useDocument, withoutDoc } from "./researchParts";
import { SearchForm, Results } from "./ResearchResults";
import { Reader } from "./ResearchReader";

function ResearchOff({ onTurnOn, pending, error }: { onTurnOn: () => void; pending: boolean; error?: string }) {
  const settings = useSettings();
  const provider = settings.data?.provider;
  return (
    <div className="rs-off">
      <h2 className="rs-off-title">Case-law search is off</h2>
      <p>
        Find case law searches and reads Canadian court decisions through{" "}
        {provider ? (
          <a href={provider.site} target="_blank" rel="noopener noreferrer">
            {provider.name}
          </a>
        ) : (
          "A2AJ (Access to Algorithmic Justice, York University)"
        )}
        , a free public service. You can save a decision to your authorities, with notes and an imported copy.
      </p>
      <p className="rs-off-note">
        <InfoCircleOutlined aria-hidden /> <b>Privacy.</b> {PRIVACY} Every request is logged in this app.
      </p>
      <p>
        <b>Coverage.</b> {provider?.coverage_note || `${GAP}. Use ⋯ → Search CanLII for those courts.`}
      </p>
      <p className="muted">The rest of the app works offline whether this is on or off.</p>
      {error && <Alert type="error" showIcon title={error} />}
      <Button type="primary" loading={pending} onClick={onTurnOn}>
        Turn on case-law search
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------- centre

export function ResearchCentre({ code, params, update, pageItems }: {
  code: string; params: URLSearchParams; update: Update;
  /** The entries of Case law's ⋯ menu, the same on every view. */
  pageItems: ContextMenuItem[];
}) {
  const qc = useQueryClient();
  const { modal } = AntApp.useApp();
  const settings = useSettings();
  const enabled = !!settings.data?.a2aj_enabled;
  const p = useMemo(() => readSearch(params), [params]);
  const doc = params.get("doc") ?? "";
  const sel = params.get("sel") ?? "";
  const search = useSearch(code, p, enabled);
  const reader = useDocument(code, doc, enabled);

  const toggle = useMutation({
    mutationFn: setEnabled,
    onSuccess: (s) => {
      qc.setQueryData(["research-settings"], s);
      // Forget results and "turned off" refusals; when turned on, the search on screen (if any) runs once.
      qc.resetQueries({ queryKey: ["research-search"] });
      qc.resetQueries({ queryKey: ["research-doc"] });
    },
  });

  // The server says it's off (e.g. turned off elsewhere): show the explanation.
  const refusedOff = isDisabled(search.error) || isDisabled(reader.error);
  useEffect(() => {
    if (refusedOff) qc.invalidateQueries({ queryKey: ["research-settings"] });
  }, [refusedOff, qc]);

  const off = settings.data ? !settings.data.a2aj_enabled : false;

  const turnOff = () => modal.confirm({
    title: "Turn off case-law search?",
    content: "Searches stop reaching A2AJ. Saved authorities stay.",
    okText: "Turn off",
    onOk: () => toggle.mutate(false),
  });
  const name = reader.data?.pages[0]?.name ?? doc;
  const header = (
    <PageHeader
      lead={doc ? <Link to={`?${withoutDoc(params)}`} className="rs-back"><ArrowLeftOutlined aria-hidden /> Results</Link> : undefined}
      title={doc ? <i>{name}</i> : "Find case law"}
      name={doc ? name : undefined}
      sub={doc ? undefined : "Canadian decisions from A2AJ, unofficial copies"}
      actions={<MoreMenu label="More case law actions" items={[
        ...pageItems,
        ...(enabled ? [{ type: "divider" as const },
          { key: "off", label: "Turn off case-law search…", icon: <StopOutlined />, onSelect: turnOff }] : []),
      ]} />}
    />
  );

  let body: ReactNode;
  if (settings.isPending) {
    body = (
      <div className="rs-block">
        <Skeleton active />
      </div>
    );
  } else if (settings.isError) {
    body = (
      <div className="rs-block">
        <Alert type="error" showIcon title="Could not load the case-law search settings" description={settings.error.message} />
      </div>
    );
  } else if (off || refusedOff) {
    body = (
      <ResearchOff
        onTurnOn={() => toggle.mutate(true)}
        pending={toggle.isPending}
        error={toggle.isError ? toggle.error.message : undefined}
      />
    );
  } else {
    body = (
      <>
        {doc && <Reader code={code} citation={doc} reader={reader} />}
        {/* Kept mounted while reading so the list keeps its scroll position. */}
        <div hidden={!!doc} className="rs-results-wrap">
          <SearchForm key={RESEARCH_KEYS.slice(0, 6).map((k) => params.get(k) ?? "").join("|")} initial={p} update={update} />
          <Results code={code} p={p} search={search} sel={sel} update={update} />
        </div>
      </>
    );
  }

  return (
    <>
      {header}
      {settings.data && <AiResearchSwitch />}
      <div className="au-scroll">{body}</div>
    </>
  );
}

/**
 * Second switch, under the case-law on/off: may AI agents search and read case law too?
 * Only while case-law search itself is on (the server refuses AI searches otherwise).
 */
function AiResearchSwitch() {
  const qc = useQueryClient();
  const settings = useSettings();
  const toggle = useMutation({
    mutationFn: setAiResearch,
    onSuccess: (next) => qc.setQueryData(["research-settings"], next),
  });
  const s = settings.data;
  if (!s) return null;
  const caseLawOn = s.a2aj_enabled;
  const on = caseLawOn && s.ai_research_enabled;
  return (
    <div className="rs-ai" role="group" aria-labelledby="rs-ai-label">
      <span className="rs-ai-state">
        Case-law search <b>{caseLawOn ? "On" : "Off"}</b>
      </span>
      <span className="rs-ai-switch">
        <Switch
          size="small"
          checked={on}
          disabled={!caseLawOn}
          loading={toggle.isPending}
          aria-labelledby="rs-ai-label"
          onChange={(v) => toggle.mutate(v)}
        />
        <span id="rs-ai-label">
          <AiIcon aria-hidden /> Let AI search case law
        </span>
        <b>{on ? "On" : "Off"}</b>
      </span>
      <span className="rs-ai-note">{caseLawOn ? AI_LIMITS : `Turn on case-law search first. ${AI_LIMITS}`}</span>
      {toggle.isError && <span className="rs-error">Could not change this: {toggle.error.message}</span>}
    </div>
  );
}
