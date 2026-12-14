import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import {
  EditOutlined,
  ExportOutlined,
  FilePdfOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  PlusOutlined,
  SendOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Segmented, Skeleton, Table, Typography } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl, claimUrl, readerUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { BrowserButtonPanel } from "@caseorg/core-web/features/capture/BrowserButton";
import type { ArgumentRow } from "../claims/legalApi";
import "@caseorg/core-web/features/chronology/chronology.css";
import "./authorities.css";
import { AuthorityForm, CitePinpointForm, NewPinpointForm } from "./AuthorityForms";
import { useAuthorityMenu } from "./authorityMenus";
import { canliiSearchUrl } from "./canlii";
import { CaseNotes } from "./CaseNotes";
import { arrowNav } from "./listNav";
import { isProposalsView, ProposalReviewPanel, ProposalsCentre, ProposalsEntry } from "./research/Proposals";
import { isResearchView, leaveResearch, ResearchCentre, ResearchSavePanel } from "./research/ResearchView";
import {
  isTreatmentView,
  TreatmentCentre,
  TreatmentListMarks,
  TreatmentReviewPanel,
  TreatmentSection,
  TREATMENT_KEYS,
} from "./research/Treatment";
import type { AuthorityDetail, AuthorityRow } from "./types";
import { formatDate } from "@caseorg/ui/time/zoneTime";

type RightTab = "details" | "pinpoint" | "cite" | "new" | "treatment";

/*
 * Arguments & law: /c/:code/authorities
 *   ?tab=authorities|arguments   ?q=  search authorities   ?id=  open one authority   ?arg=  select one argument
 *   ?id=&pin=  open the authority with one of its pinpoints selected and scrolled into view (citation links)
 *   ?button=1  show how to add the "Send to Case Organizer" browser button (left panel; captures land on /capture)
 *   ?view=research  "Find case law" (A2AJ search, reader, save); its own parameters are listed in research/ResearchView.tsx
 *   ?view=proposals  "AI suggestions": review authorities an AI proposed; parameters in research/Proposals.tsx
 *   ?view=treatment&id=  the cases citing that authority and how each treated it; parameters in research/Treatment.tsx
 * Authorities are shared by every proceeding; their uses (and imported copies) are shown per proceeding.
 *
 * Left: authorities (search) and arguments. Centre: the selected authority's pinpoints, or the
 * authority / argument index. Right: authority details and the add, edit and cite forms.
 */
export function AuthoritiesPage() {
  const { code = "" } = useParams();
  return <ArgumentsAndLaw key={code} code={code} />;
}

function sideDot(side: string) {
  return side === "ours" ? "u5-dot-core" : side === "opposing" ? "u5-dot-later" : "";
}

function ArgumentsAndLaw({ code }: { code: string }) {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "arguments" ? "arguments" : "authorities";
  const authorityScope = params.get("scope") === "library" ? "library" : "case";
  const q = params.get("q") ?? "";
  const openId = Number(params.get("id")) || undefined;
  const argId = Number(params.get("arg")) || undefined;
  const pinId = Number(params.get("pin")) || undefined;
  const findCaseLaw = isResearchView(params);
  const proposals = isProposalsView(params);
  /** One of the side views (Find case law, AI suggestions) replaces the centre and right panels. */
  const research = findCaseLaw || proposals;
  /** The treatment list of the open authority (centre), with a Treatment tab on the right. */
  const treatment = !research && !!openId && isTreatmentView(params);
  const showButton = params.get("button") === "1";
  const [rightTab, setRightTab] = useState<RightTab>("details");
  const [citePin, setCitePin] = useState<number | undefined>();
  const [editing, setEditing] = useState(false);
  const [revealCount, setRevealCount] = useState(0);
  /** "Add note…" from the list menu: the authority whose new-note box takes focus once it shows. */
  const [noteFor, setNoteFor] = useState<number>();
  const noteFocused = useCallback(() => setNoteFor(undefined), []);

  function update(next: Record<string, string | undefined>, replace = false) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace });
  }

  const list = useQuery({
    queryKey: ["authorities", code, q],
    queryFn: () => api<AuthorityRow[]>(`proceedings/${code}/authorities${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  });
  const allRows = list.data ?? [];
  const caseRows = allRows.filter((r) => r.use_count > 0 || r.case_note_count > 0 || !!r.copy || r.id === openId);
  const visibleRows = authorityScope === "library" ? allRows : caseRows;
  const args = useQuery({
    queryKey: ["arguments", code, "all"],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments`),
  });
  const detail = useQuery({
    queryKey: ["authority", code, openId],
    queryFn: () => api<AuthorityDetail>(`proceedings/${code}/authorities/${openId}`),
    enabled: !!openId,
  });
  const a = openId ? detail.data : undefined;
  const selectedArg = args.data?.find((x) => x.id === argId);

  function openAuthority(id: number) {
    update({ id: String(id), pin: undefined, tab: undefined, ...leaveResearch() }, !research && !treatment);
    setCitePin(undefined);
    setEditing(false);
    setRightTab("details");
  }

  /** After a link to an authority (e.g. "Already saved") navigates: show its details. */
  function showDetails() {
    setCitePin(undefined);
    setEditing(false);
    setRightTab("details");
  }

  // A citation link (?pin=) selects one pinpoint: scroll it into view once the authority loads.
  const pinLoaded = !!a?.pinpoints.some((p) => p.id === pinId);
  useEffect(() => {
    if (!pinId || !pinLoaded) return;
    document.getElementById(`au-pin-${pinId}`)?.scrollIntoView({ block: "center" });
  }, [pinId, pinLoaded]);

  // Open the authority last used in this proceeding (else the first) instead of an index that repeats the list
  // on the left. Once per visit, so clearing the selection afterwards is respected.
  const autoOpened = useRef(false);
  useEffect(() => {
    if (openId) {
      autoOpened.current = true;
      try {
        localStorage.setItem(`caseorg:authority:${code}`, String(openId));
      } catch {
        /* storage unavailable: nothing to remember */
      }
      return;
    }
    if (autoOpened.current || research || tab !== "authorities" || q || !visibleRows.length) return;
    autoOpened.current = true;
    let last: number | undefined;
    try {
      last = Number(localStorage.getItem(`caseorg:authority:${code}`)) || undefined;
    } catch {
      last = undefined;
    }
    const target = visibleRows.find((r) => r.id === last) ?? visibleRows[0];
    update({ id: String(target.id) }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs when the list or the selection changes
  }, [openId, list.data, authorityScope, research, tab, q, code]);

  function openTab(t: RightTab) {
    setRightTab(t);
    setRevealCount((n) => n + 1);
  }

  /** Open an authority (if it is not the open one) and show one right-hand tab. */
  function openWith(id: number, t: RightTab, edit = false) {
    if (id !== openId || research || treatment || tab !== "authorities") openAuthority(id);
    setEditing(edit);
    openTab(t);
  }

  const rowMenu = useContextMenuAt();
  const authorityMenu = useAuthorityMenu(code, {
    open: openAuthority,
    edit: (id) => openWith(id, "details", true),
    addPinpoint: (id) => openWith(id, "pinpoint"),
    addNote: (id) => {
      openWith(id, "details");
      setNoteFor(id);
    },
    openTreatment: (r) => {
      update({
        id: String(r.id),
        pin: undefined,
        tab: undefined,
        ...leaveResearch(),
        ...Object.fromEntries(TREATMENT_KEYS.map((k) => [k, undefined])),
        view: "treatment",
        tf: r.treatment?.new_count ? "new" : undefined,
      });
      setEditing(false);
    },
  });

  // ---------------------------------------------------------------- left
  const left = (
    <>
      <PanelSection title="Authorities" count={visibleRows.length}>
        <div style={{ margin: "0 -12px" }}>
          <div className="au-search">
            <Segmented
              size="small"
              block
              aria-label="Authority scope"
              value={authorityScope}
              onChange={(v) => update({ scope: v === "library" ? "library" : undefined })}
              options={[
                { value: "case", label: `This case (${caseRows.length})` },
                { value: "library", label: `Library (${allRows.length})` },
              ]}
              style={{ marginBottom: 6 }}
            />
            <Input.Search
              key={q}
              allowClear
              size="small"
              aria-label="Search authorities"
              placeholder="Name, citation, court or proposition"
              defaultValue={q}
              onSearch={(v) => update({ q: v.trim() || undefined })}
            />
            <Input.Search
              size="small"
              aria-label="Search CanLII in your browser"
              placeholder="Search CanLII (opens your browser)"
              enterButton={<ExportOutlined aria-label="Search CanLII" />}
              style={{ marginTop: 4 }}
              onSearch={(v) => {
                const t = v.trim();
                if (t) window.open(canliiSearchUrl(t), "_blank", "noopener,noreferrer");
              }}
            />
          </div>
          <ListRow
            selected={findCaseLaw}
            onClick={() => update({ ...leaveResearch(), view: "research" })}
            title={
              <>
                <FileSearchOutlined aria-hidden style={{ marginRight: 6 }} />
                Find case law
              </>
            }
            meta="A2AJ"
          />
          <ProposalsEntry code={code} selected={proposals} onOpen={() => update({ ...leaveResearch(), view: "proposals" })} />
          <ListRow
            aria-expanded={showButton}
            aria-controls="browser-button-panel"
            onClick={() => update({ button: showButton ? undefined : "1" })}
            title={
              <>
                <SendOutlined aria-hidden style={{ marginRight: 6 }} />
                Browser button
              </>
            }
            meta={showButton ? "Hide" : "Set up"}
          />
          {showButton && <BrowserButtonPanel />}
          {list.isError && <p className="u5-hint">Could not load authorities: {list.error.message}</p>}
          {list.isPending && <p className="u5-hint">Loading…</p>}
          {!list.isPending && visibleRows.length === 0 && (
            <p className="u5-hint">
              {q
                ? authorityScope === "case" && allRows.length > 0
                  ? (
                    <>
                      No match in this case for “{q}”.{" "}
                      <Button type="link" size="small" style={{ padding: 0 }} onClick={() => update({ scope: "library" })}>
                        Show {allRows.length} in library
                      </Button>
                    </>
                  )
                  : `No authority matches “${q}”.`
                : authorityScope === "case" && allRows.length > 0
                  ? (
                    <>
                      No authorities used in this case yet.{" "}
                      <Button type="link" size="small" style={{ padding: 0 }} onClick={() => update({ scope: "library" })}>
                        Browse library ({allRows.length})
                      </Button>
                    </>
                  )
                  : "No authorities yet."}
            </p>
          )}
          <div onKeyDown={arrowNav}>
            {visibleRows.map((r) => (
              <ListRow
                key={r.id}
                selected={!research && tab === "authorities" && r.id === openId}
                onClick={() => openAuthority(r.id)}
                {...rowMenu.bind(() => authorityMenu(r))}
                title={<i title={r.style_of_cause}>{r.style_of_cause}</i>}
                trailing={
                  r.use_count || r.case_note_count || r.treatment?.negative_count || r.treatment?.new_count ? (
                    <>
                      <TreatmentListMarks t={r.treatment} />
                      {r.case_note_count > 0 && (
                        <span
                          className="num muted au-note-count"
                          title={`${r.case_note_count} note(s) for ${code}`}
                          aria-label={`${r.case_note_count} note(s) for ${code}`}
                        >
                          <FileTextOutlined aria-hidden />
                          {r.case_note_count}
                        </span>
                      )}
                      {r.use_count > 0 && (
                        <span className="num muted" title={`Used ${r.use_count} time(s) in ${code}`} style={{ marginLeft: 6 }}>
                          {r.use_count}
                        </span>
                      )}
                    </>
                  ) : undefined
                }
                secondary={
                  <span title={[r.neutral_citation || r.reporter_citation || r.citation, r.court].filter(Boolean).join(" · ")}>
                    <span className="mono">{r.neutral_citation || r.reporter_citation || r.citation}</span>
                    {r.court && ` · ${r.court}`}
                  </span>
                }
              />
            ))}
          </div>
          {rowMenu.menu}
        </div>
      </PanelSection>
      <PanelSection title="Arguments" count={args.data?.length}>
        <div style={{ margin: "0 -12px" }}>
          <ListRow
            selected={!research && tab === "arguments" && !argId}
            onClick={() => update({ tab: "arguments", arg: undefined, ...leaveResearch() }, !research)}
            title="All arguments"
            trailing={<span className="num muted">{args.data?.length ?? ""}</span>}
          />
          {args.isError && <p className="u5-hint">Could not load arguments: {args.error.message}</p>}
          <div onKeyDown={arrowNav}>
            {args.data?.map((x) => (
              <ListRow
                key={x.id}
                className="au-arg-row"
                selected={!research && tab === "arguments" && x.id === argId}
                onClick={() => update({ tab: "arguments", arg: String(x.id), ...leaveResearch() }, !research)}
                title={
                  <span className="au-arg-title">
                    <span className={`dot ${sideDot(x.side)}`} aria-hidden />
                    <span className="au-arg-text" title={x.title}>
                      {x.title}
                    </span>
                  </span>
                }
                meta={
                  <span className="au-arg-meta">
                    <span className="muted">{x.side_label}</span>
                    <RefLink to={`${claimUrl(code, x.claim)}?tab=arguments`} title={`Open ${x.claim}'s arguments`}>
                      <span className="id">{x.claim}</span>
                    </RefLink>
                  </span>
                }
                withLinks
              />
            ))}
          </div>
        </div>
      </PanelSection>
    </>
  );

  // ---------------------------------------------------------------- centre
  let centre;
  if (proposals) {
    centre = <ProposalsCentre code={code} params={params} update={update} />;
  } else if (research) {
    centre = <ResearchCentre code={code} params={params} update={update} />;
  } else if (treatment) {
    centre = (
      <TreatmentCentre
        code={code}
        authority={a}
        authorityId={openId!}
        params={params}
        update={update}
        onSelect={() => setRightTab("treatment")}
      />
    );
  } else if (tab === "arguments") {
    centre = (
      <>
        <Toolbar>
          <h1 className="au-title">{code} arguments</h1>
          {selectedArg && <RecordLinks code={code} source={`argument:${selectedArg.id}`} />}
          <span className="muted u5-tb-fill">Add arguments from an allegation's Arguments tab.</span>
        </Toolbar>
        <div className="au-scroll">
          {args.isPending ? (
            <div style={{ padding: 16 }}>
              <Skeleton active />
            </div>
          ) : args.isError ? (
            <div style={{ padding: 16 }}>
              <Alert type="error" title="Could not load arguments" description={args.error.message} />
            </div>
          ) : (
            <Table<ArgumentRow>
              className="au-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={args.data}
              locale={{ emptyText: "No arguments yet. Add them from an allegation's Arguments tab." }}
              rowClassName={(r) => (r.id === argId ? "au-selected" : "")}
              onRow={(r) => ({
                tabIndex: 0,
                onClick: () => update({ arg: String(r.id) }, true),
                onKeyDown: (e) => {
                  if (e.key === "Enter") update({ arg: String(r.id) }, true);
                },
              })}
              columns={[
                {
                  title: "Allegation",
                  key: "claim",
                  width: 200,
                  render: (_, x) => (
                    <RefLink to={`${claimUrl(code, x.claim)}?tab=arguments`} title={`Open ${x.claim}'s arguments`}>
                      <span className="id">{x.claim}</span> · {x.claim_title}
                    </RefLink>
                  ),
                },
                {
                  title: "Side",
                  key: "side",
                  width: 110,
                  render: (_, x) => (
                    <span className="u5-flag">
                      <span className={`dot ${sideDot(x.side)}`} aria-hidden />
                      {x.side_label}
                    </span>
                  ),
                },
                { title: "Proposition", dataIndex: "title", key: "title" },
                { title: "Status", dataIndex: "status", key: "status", width: 80, render: (s: string) => (s === "final" ? "Final" : "Draft") },
                { title: "Evidence", key: "ev", width: 80, className: "num", align: "right", render: (_, x) => x.evidence.length },
                { title: "Law", key: "law", width: 56, className: "num", align: "right", render: (_, x) => x.authorities.length },
              ]}
            />
          )}
        </div>
      </>
    );
  } else if (!openId) {
    // Only before the first authority opens, or when there is none: the list on the left is the index.
    centre = (
      <>
        <Toolbar>
          <h1 className="au-title">{code} arguments &amp; law</h1>
          <span className="muted u5-tb-fill">Enter a decision once, pin its paragraphs to arguments in any proceeding.</span>
          <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => openTab("new")}>
            New authority
          </Button>
        </Toolbar>
        <div className="u5-pad">
          {list.isError ? (
            <Alert type="error" title="Could not load authorities" description={list.error.message} />
          ) : list.isPending ? (
            <Skeleton active />
          ) : (
            <p className="u5-hint">
              {visibleRows.length
                ? q
                  ? "Choose a matching authority on the left."
                  : "Choose an authority on the left."
                : q
                  ? `No authority matches “${q}” in ${authorityScope === "case" ? "this case" : "the library"}.`
                  : authorityScope === "case" && allRows.length > 0
                    ? (
                      <>
                        No authorities used in this case yet. Add one with New authority, use Find case law, or{" "}
                        <Button type="link" size="small" style={{ padding: 0 }} onClick={() => update({ scope: "library" })}>
                          browse the shared library ({allRows.length})
                        </Button>
                        .
                      </>
                    )
                    : "No authorities yet. Add one with New authority, or use Find case law on the left."}
            </p>
          )}
        </div>
      </>
    );
  } else {
    centre = (
      <>
        <Toolbar>
          {a && <RecordLinks code={code} source={`authority:${a.id}`} />}
          <h1 className="au-title" title={a?.style_of_cause}>
            <i>{a?.style_of_cause ?? "Authority"}</i>
          </h1>
          <span className="mono muted u5-tb-fill" title={a ? [a.neutral_citation, a.reporter_citation].filter(Boolean).join(" · ") : undefined}>
            {a ? [a.neutral_citation, a.reporter_citation].filter(Boolean).join(" · ") : ""}
          </span>
          {a && (
            <Button size="small" icon={<PlusOutlined />} onClick={() => openTab("pinpoint")}>
              Add pinpoint
            </Button>
          )}
          <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => openTab("new")}>
            New authority
          </Button>
        </Toolbar>
        <div className="au-scroll">
          {detail.isPending ? (
            <div style={{ padding: 16 }}>
              <Skeleton active />
            </div>
          ) : detail.isError ? (
            <div style={{ padding: 16 }}>
              <Alert type="error" title="Could not load this authority" description={detail.error.message} />
            </div>
          ) : a ? (
            <>
              <div className="au-head">
                Pinpoints <span className="num">{a.pinpoints.length}</span>
              </div>
              {a.pinpoints.length === 0 && (
                <p className="u5-hint" style={{ padding: "8px 16px" }}>
                  No pinpoints yet. Add one with “Add pinpoint”.
                </p>
              )}
              {pinId && !pinLoaded && a.pinpoints.length > 0 && (
                <p className="u5-hint" style={{ padding: "8px 16px" }}>
                  The linked pinpoint is no longer on this authority.
                </p>
              )}
              {a.pinpoints.map((p) => (
                <div
                  key={p.id}
                  id={`au-pin-${p.id}`}
                  className="au-pin"
                  aria-current={(rightTab === "cite" ? citePin === p.id : pinId === p.id) ? "true" : undefined}
                >
                  <span className="au-pin-label">{p.label}</span>
                  <div className="au-pin-body">
                    <div>{p.proposition}</div>
                    {p.quote && <div className="quote u5-quote">“{p.quote}”</div>}
                    {(p.verified_on || p.treatment_checked_on || p.source || p.source_hidden) && (
                      <div className="au-meta">
                        {p.verified_on && (
                          <span className="u5-flag">
                            <span className="dot u5-dot-ok" aria-hidden />
                            Checked <span className="num">{p.verified_on}</span>
                          </span>
                        )}
                        {p.treatment_checked_on && (
                          <span>
                            Treatment checked <span className="num">{p.treatment_checked_on}</span>
                          </span>
                        )}
                        {p.source && (
                          <RefLink
                            to={readerUrl(code, p.source.label, p.source.version, p.source.page_start, { anchor: p.source.anchor_id })}
                            title={`Open ${p.source.label} at page ${p.source.page_start}`}
                            className="au-ref"
                          >
                            <FilePdfOutlined aria-hidden /> <span className="id">{p.source.label}</span> p.
                            <span className="num">{p.source.page_start}</span>
                          </RefLink>
                        )}
                        {p.source_hidden && <span>Passage not available in {code}</span>}
                      </div>
                    )}
                    <div className="au-uses">
                      <span className="muted">Where used in {code}:</span>
                      {p.uses.length === 0 ? (
                        <span className="muted">not yet</span>
                      ) : (
                        p.uses.map((u) => (
                          <span key={u.id} className="au-use">
                            <span className={`dot au-dot-${u.role}`} aria-hidden />
                            {u.claim ? (
                              <RefLink
                                to={`${claimUrl(code, u.claim)}?tab=${u.argument ? "arguments" : "authorities"}`}
                                title={`Open ${u.claim}`}
                              >
                                <span className="id">{u.claim}</span> · {u.argument ? u.argument.title : "allegation"}
                              </RefLink>
                            ) : (
                              <span>{u.argument ? u.argument.title : "allegation"}</span>
                            )}{" "}
                            <span className="muted">· {u.role_label}</span>
                          </span>
                        ))
                      )}
                    </div>
                  </div>
                  <div>
                    <Button
                      size="small"
                      type="text"
                      onClick={() => {
                        setCitePin(p.id);
                        if (pinId && pinId !== p.id) update({ pin: String(p.id) }, true);
                        openTab("cite");
                      }}
                    >
                      Cite in {code}…
                    </Button>
                  </div>
                </div>
              ))}
            </>
          ) : null}
        </div>
      </>
    );
  }

  // ---------------------------------------------------------------- right
  const needAuthority = (what: string) => <p className="u5-hint">Select an authority on the left to {what}.</p>;
  const details = a ? (
    editing ? (
      <div className="u5-pad">
        <AuthorityForm
          key={a.id}
          code={code}
          authority={a}
          onDone={() => setEditing(false)}
          onCancel={() => setEditing(false)}
          onOpenExisting={showDetails}
        />
      </div>
    ) : (
      <>
        <div className="au-detail-head">
          <div className="au-name">{a.style_of_cause}</div>
          <div className="mono muted">{[a.neutral_citation, a.reporter_citation].filter(Boolean).join(" · ")}</div>
        </div>
        <div className="chr-actions">
          <Button size="small" type="text" icon={<EditOutlined />} onClick={() => setEditing(true)}>
            Edit
          </Button>
          {a.canlii_url && (
            <Button
              size="small"
              type="text"
              icon={<ExportOutlined />}
              href={a.canlii_url}
              target="_blank"
              rel="noopener noreferrer"
              title={a.canlii_url}
            >
              Open on CanLII
            </Button>
          )}
          {a.canlii_search_url && (
            <Button
              size="small"
              type="text"
              icon={<ExportOutlined />}
              href={a.canlii_search_url}
              target="_blank"
              rel="noopener noreferrer"
              title={a.canlii_search_url}
            >
              Search on CanLII
            </Button>
          )}
        </div>
        {a.canlii_url && a.canlii_url_derived && (
          <div className="au-ext-hint" style={{ padding: "0 12px 4px" }}>
            CanLII link built from the citation — check it opens.
          </div>
        )}
        <PanelSection title="Authority">
          <PropertyList>
            <Prop label="Court">{a.court || null}</Prop>
            <Prop label="Year">{a.year ? <span className="num">{a.year}</span> : null}</Prop>
            {a.decision_date && (
              <Prop label="Decided">
                <span className="num">{a.decision_date}</span>
              </Prop>
            )}
            {a.docket_number && (
              <Prop label="Docket">
                <span className="mono">{a.docket_number}</span>
              </Prop>
            )}
            {a.language && <Prop label="Language">{a.language === "fr" ? "French" : a.language === "en" ? "English" : a.language}</Prop>}
            <Prop label="Jurisdiction">{a.jurisdiction || null}</Prop>
            <Prop label="Address">
              {a.url ? (
                <Typography.Text copyable style={{ wordBreak: "break-all" }}>
                  {a.url}
                </Typography.Text>
              ) : null}
            </Prop>
            <Prop label="Imported copy">
              {a.copy ? (
                <RefLink to={readerUrl(code, a.copy.label)} title={`Open ${a.copy.label} in the reader`} className="au-ref">
                  <FilePdfOutlined aria-hidden /> <span className="id">{a.copy.label}</span> · {a.copy.title}
                </RefLink>
              ) : a.copy_hidden ? (
                <span className="muted">Not available in {code}</span>
              ) : (
                <span className="muted">None imported</span>
              )}
            </Prop>
            <Prop label="Pinpoints">
              <span className="num">{a.pinpoints.length}</span>
            </Prop>
            <Prop label={`Used in ${code}`}>
              <span className="num">{a.use_count}</span>
            </Prop>
          </PropertyList>
          <div className="muted" style={{ fontSize: 12, lineHeight: "16px", marginTop: 8 }}>
            The address is kept as text; the app never fetches it. CanLII links open in your own browser.
          </div>
        </PanelSection>
        <TreatmentSection code={code} authority={a} params={params} />
        <CaseNotes code={code} authority={a} focusNew={noteFor === a.id} onFocused={noteFocused} />
        <PanelSection title="General notes">
          <div className="au-sub">Shared across all cases</div>
          {a.notes ? <div className="au-text">{a.notes}</div> : <span className="muted">None. Add them with Edit.</span>}
        </PanelSection>
      </>
    )
  ) : openId && detail.isPending ? (
    <div className="u5-pad">
      <Skeleton active />
    </div>
  ) : (
    needAuthority("see its details")
  );

  const right = research
    ? {
        label: "Find case law",
        activeTab: "save",
        tabs: [{ key: "save", label: "Save", children: <ResearchSavePanel code={code} params={params} /> }],
      }
    : tab === "arguments"
      ? {
          label: "Argument",
          title: "Argument",
          content: selectedArg ? (
            <ArgumentDetail code={code} arg={selectedArg} />
          ) : (
            <p className="u5-hint">Select an argument to see its details.</p>
          ),
        }
      : {
          label: "Authority",
          activeTab: rightTab === "treatment" && !treatment ? "details" : rightTab,
          onTabChange: (k: string) => setRightTab(k as RightTab),
          tabs: [
            { key: "details", label: "Details", children: details },
            ...(treatment
              ? [
                  {
                    key: "treatment",
                    label: "Treatment",
                    children: <TreatmentReviewPanel code={code} authorityId={openId!} params={params} />,
                  },
                ]
              : []),
            ...(a
              ? [
                  {
                    key: "pinpoint",
                    label: "Add pinpoint",
                    children: (
                      <div className="u5-pad">
                        <NewPinpointForm key={a.id} code={code} authorityId={a.id} />
                      </div>
                    ),
                  },
                  {
                    key: "cite",
                    label: "Cite",
                    children: (
                      <div className="u5-pad">
                        <CitePinpointForm
                          key={a.id}
                          code={code}
                          authority={a}
                          pinpointId={citePin}
                          onPinpoint={setCitePin}
                          onDone={() => setRightTab("details")}
                        />
                      </div>
                    ),
                  },
                ]
              : []),
            // The form tab appears while it is in use; "New authority" in the centre opens it.
            ...(rightTab === "new"
              ? [
                  {
                    key: "new",
                    label: "New authority",
                    children: (
                      <div className="u5-pad">
                        <AuthorityForm code={code} onDone={(id) => openAuthority(id)} onOpenExisting={showDetails} />
                      </div>
                    ),
                  },
                ]
              : []),
          ],
        };

  return (
    <Workspace
      id="authorities"
      reveal={{
        right: research
          ? params.get(proposals ? "prop" : "sel") || undefined
          : openId || argId || revealCount
            ? `${openId ?? ""}-${argId ?? ""}-${revealCount}-${treatment ? (params.get("tsel") ?? "") : ""}`
            : undefined,
      }}
      left={{ title: "Arguments & law", label: "Authorities and arguments", content: left }}
      right={
        proposals
          ? {
              label: "AI suggestions",
              activeTab: "review",
              tabs: [{ key: "review", label: "Review", children: <ProposalReviewPanel code={code} params={params} /> }],
            }
          : right
      }
    >
      {centre}
    </Workspace>
  );
}

function ArgumentDetail({ code, arg }: { code: string; arg: ArgumentRow }) {
  return (
    <>
      <div className="au-detail-head">
        <div className="au-arg-head">{arg.title}</div>
        <RefLink to={`${claimUrl(code, arg.claim)}?tab=arguments`} title={`Open ${arg.claim}'s arguments`}>
          Open in <span className="id">{arg.claim}</span>
        </RefLink>
        <RefLink to={`${claimUrl(code, arg.claim)}?tab=authorities&memo=1`} title={`AI drafts a research memo for ${arg.claim}`}>
          Draft research memo (AI)
        </RefLink>
      </div>
      <PanelSection title="Argument">
        <PropertyList>
          <Prop label="Allegation">
            <RefLink to={`${claimUrl(code, arg.claim)}?tab=arguments`} title={`Open ${arg.claim}'s arguments`}>
              <span className="id">{arg.claim}</span> · {arg.claim_title}
            </RefLink>
          </Prop>
          <Prop label="Side">
            <span className="u5-flag">
              <span className={`dot ${sideDot(arg.side)}`} aria-hidden />
              {arg.side_label}
            </span>
          </Prop>
          <Prop label="Party">{arg.party ? arg.party.name : null}</Prop>
          <Prop label="Status">{arg.status === "final" ? "Final" : "Draft"}</Prop>
          <Prop label="Author">{arg.author || null}</Prop>
          <Prop label="Updated">
            <span className="num">{formatDate(arg.updated_at)}</span>
          </Prop>
        </PropertyList>
      </PanelSection>
      {arg.text && (
        <PanelSection title="Text">
          <div className="au-text">{arg.text}</div>
        </PanelSection>
      )}
      {arg.open_questions && (
        <PanelSection title="Open questions">
          <div className="au-text">{arg.open_questions}</div>
        </PanelSection>
      )}
      <PanelSection title="Law" count={arg.authorities.length}>
        {arg.authorities.length === 0 ? (
          <span className="muted">None cited.</span>
        ) : (
          arg.authorities.map((u) => (
            <div key={u.id} className="au-use" style={{ padding: "2px 0" }}>
              <span className={`dot au-dot-${u.role}`} aria-hidden />
              <RefLink to={authorityUrl(code, u.authority.id)} title="Open the authority">
                <i>{u.authority.style_of_cause}</i> <span className="mono">{u.pinpoint.label}</span>
              </RefLink>{" "}
              <span className="muted">· {u.role_label}</span>
            </div>
          ))
        )}
      </PanelSection>
      <PanelSection title="Evidence" count={arg.evidence.length}>
        {arg.evidence.length === 0 ? (
          <span className="muted">None linked.</span>
        ) : (
          arg.evidence.map((ev) => (
            <div key={ev.link_id} style={{ padding: "2px 0" }}>
              <RefLink
                to={readerUrl(code, ev.use.label, ev.use.version, ev.use.page_start, { anchor: ev.use.anchor_id })}
                title="Open the passage in the reader"
              >
                <span className="mono">{ev.use.label}</span>
              </RefLink>{" "}
              <span className="muted">
                · {ev.role}
                {ev.note ? ` · ${ev.note}` : ""}
              </span>
            </div>
          ))
        )}
      </PanelSection>
    </>
  );
}
