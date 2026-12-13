import { CheckOutlined, CopyOutlined, ExportOutlined, SendOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Form, Input, InputNumber, Segmented, Select, Skeleton } from "antd";
import { useLayoutEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, authorityUrl, claimUrl } from "@caseorg/ui/links/urls";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "@caseorg/legal-web/features/authorities/authorities.css";
import { duplicateOf, PINPOINT_ROLES, type PinpointRole } from "@caseorg/legal-web/features/authorities/types";
import "../chronology/chronology.css";
import type { ArgumentRow } from "@caseorg/legal-web/features/claims/legalApi";
import { capture, capturePreview, type CaptureIn, type CapturePreview } from "./api";
import { readCaptureFragment, type CapturedPage } from "./bookmarklet";
import "./capture.css";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";

/*
 * /capture[?p=CODE]#u=…&t=…&s=…   "Send to Case Organizer": what the browser button sent (page address, title,
 * highlighted text), checked by the user and saved as an authority + pinpoint (+ a note for this case).
 *
 * The fragment is read once and removed from the address bar straight away (a history *replace*), so the
 * captured text is not left in the browser's history list. It is kept in that history entry's state instead,
 * so Back/Forward and reload still show it. Nothing is saved until Save.
 */

const LAST_CAPTURE_PROCEEDING = "caseorg:capture:proceeding";

function rememberedCaptureProceeding(): string | null {
  try {
    return localStorage.getItem(LAST_CAPTURE_PROCEEDING);
  } catch {
    return null;
  }
}

function rememberCaptureProceeding(code: string) {
  try {
    localStorage.setItem(LAST_CAPTURE_PROCEEDING, code);
  } catch {
    /* storage unavailable: the choice just isn't remembered */
  }
}

/** What a finished capture leaves in the history entry, so Back shows "Saved" rather than the form again. */
interface SavedCapture {
  code: string;
  authorityId: number;
  styleOfCause: string;
  citation: string;
  pinpointLabel: string | null;
  attachedTo: { claim: string | null; argument: { id: number; title: string } | null } | null;
  noteSaved: boolean;
}

interface CaptureState {
  capture?: CapturedPage;
  saved?: SavedCapture;
}

export function CapturePage() {
  const location = useLocation();
  const navigate = useNavigate();
  const state = (location.state ?? {}) as CaptureState;
  const fromHash = useMemo(() => readCaptureFragment(location.hash), [location.hash]);
  const page = fromHash ?? state.capture ?? null;

  // Clear the fragment from the address bar as soon as it has been read.
  useLayoutEffect(() => {
    if (!location.hash) return;
    navigate(
      { pathname: location.pathname, search: location.search, hash: "" },
      { replace: true, state: fromHash ? { capture: fromHash } : location.state },
    );
  }, [location.hash, location.pathname, location.search, location.state, fromHash, navigate]);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const list = proceedings.data ?? [];
  const asked = new URLSearchParams(location.search).get("p");
  const code =
    [asked, rememberedCaptureProceeding(), rememberedProceeding()]
      .map((c) => list.find((p) => p.code === c)?.code)
      .find(Boolean) ?? list[0]?.code;

  function pickProceeding(next: string) {
    rememberCaptureProceeding(next);
    const s = new URLSearchParams(location.search);
    s.set("p", next);
    navigate({ pathname: location.pathname, search: `?${s}` }, { replace: true, state: location.state });
  }

  function saved(result: SavedCapture) {
    navigate(
      { pathname: location.pathname, search: location.search },
      { replace: true, state: { capture: page ?? undefined, saved: result } satisfies CaptureState },
    );
  }

  const done = state.saved;
  const { message } = AntApp.useApp();
  const copy = (text: string, what: string) => sharedCopy(message, text, what);
  const left = (
    <>
      <PanelSection title="Save to proceeding" count={proceedings.data?.length}>
        <div style={{ margin: "0 -12px" }}>
          {proceedings.isPending && <p className="u5-hint">Loading…</p>}
          {proceedings.isError && <p className="u5-hint">Could not load proceedings: {proceedings.error.message}</p>}
          {list.map((p) => (
            <ContextMenu
              key={p.code}
              label={`Actions for ${p.code}`}
              items={() => [
                {
                  key: "pick",
                  label: "Save to this proceeding",
                  icon: <CheckOutlined />,
                  disabled: !!done || p.code === code,
                  reason: done ? "Already saved" : "Already chosen",
                  onSelect: () => pickProceeding(p.code),
                },
                { type: "divider" },
                { key: "copy-code", label: "Copy code", icon: <CopyOutlined />, onSelect: () => copy(p.code, "Code") },
                { key: "copy-title", label: "Copy title", icon: <CopyOutlined />, onSelect: () => copy(p.title, "Title") },
              ]}
            >
              <ListRow
                selected={p.code === code}
                disabled={!!done}
                onClick={() => pickProceeding(p.code)}
                title={<span className="mono">{p.code}</span>}
                secondary={<span title={p.title}>{p.title}</span>}
              />
            </ContextMenu>
          ))}
        </div>
      </PanelSection>
      {page && (
        <PanelSection title="Captured page">
          <PropertyList labelWidth={56}>
            <Prop label="Title">{page.title || null}</Prop>
            <Prop label="Address">
              {/^https?:\/\//i.test(page.url) ? (
                <a href={page.url} target="_blank" rel="noopener noreferrer" className="cap-url" title="Open the page in your browser">
                  {page.url} <ExportOutlined aria-label="opens in a new tab" />
                </a>
              ) : (
                page.url || null
              )}
            </Prop>
            <Prop label="Text">
              {page.selection ? (
                <span className="num">{page.selection.length.toLocaleString()} characters</span>
              ) : (
                <span className="muted">Nothing highlighted</span>
              )}
            </Prop>
          </PropertyList>
          <div className="cap-fine">Only the address, title and highlighted text were sent. The app never fetches the page.</div>
        </PanelSection>
      )}
    </>
  );

  let centre;
  if (done) {
    centre = <CaptureDone saved={done} />;
  } else if (!page) {
    centre = (
      <>
        <Toolbar>
          <h1 className="au-title">Send to Cortex Case</h1>
        </Toolbar>
        <div className="cap-empty">
          <SendOutlined className="cap-empty-icon" aria-hidden />
          <p className="cap-empty-title">Nothing was captured</p>
          <p className="muted">
            Add the browser button from{" "}
            {code ? (
              <RefLink to={`/c/${code}/authorities?button=1`} title="Show the browser button">
                Arguments &amp; law → Browser button
              </RefLink>
            ) : (
              "Arguments & law → Browser button"
            )}
            , then highlight a paragraph on a judgment and click the button.
          </p>
        </div>
      </>
    );
  } else if (proceedings.isPending) {
    centre = (
      <div className="cap-body">
        <Skeleton active />
      </div>
    );
  } else if (!code) {
    centre = (
      <div className="cap-empty">
        <SendOutlined className="cap-empty-icon" aria-hidden />
        <p className="cap-empty-title">No proceeding yet</p>
        <p className="muted">Create a proceeding first, then use the browser button again.</p>
      </div>
    );
  } else {
    centre = <CaptureForm key={code} code={code} page={page} onSaved={saved} />;
  }

  return (
    <Workspace
      id="capture"
      left={{ title: "Send to Cortex Case", label: "Proceeding and captured page", content: left }}
      right={
        page
          ? { title: "Highlighted text", label: "Highlighted text", content: <HighlightedText page={page} /> }
          : undefined
      }
    >
      {centre}
    </Workspace>
  );
}

function HighlightedText({ page }: { page: CapturedPage }) {
  if (!page.selection) return <p className="u5-hint">Nothing was highlighted. You can still save the authority.</p>;
  return (
    <div className="u5-pad">
      <div className="cap-selection">{page.selection}</div>
    </div>
  );
}

// ------------------------------------------------------------------ the form

type Mode = "existing" | "new";

interface FormValues {
  mode: Mode;
  authority: Record<string, unknown>;
  withPinpoint: boolean;
  pinpoint: { kind: "para" | "page"; start?: string; end?: string; proposition?: string; quote?: string };
  case_note?: string;
  claim?: string;
  argument_id?: number;
  role: PinpointRole;
}

function CaptureForm({ code, page, onSaved }: { code: string; page: CapturedPage; onSaved: (s: SavedCapture) => void }) {
  const preview = useQuery({
    queryKey: ["capture-preview", code, page.url, page.title, page.selection],
    queryFn: () => capturePreview(code, page),
    staleTime: Infinity,
    retry: false,
  });
  return (
    <>
      <Toolbar>
        <h1 className="au-title">Save to {code}</h1>
        <span className="muted u5-tb-fill">Check the fields, say what the passage stands for, then Save.</span>
      </Toolbar>
      <div className="au-scroll">
        {preview.isPending ? (
          <div className="cap-body">
            <Skeleton active />
          </div>
        ) : preview.isError ? (
          <div className="cap-body">
            <Alert type="error" title="Could not read the captured page" description={preview.error.message} />
          </div>
        ) : (
          <CaptureFields code={code} preview={preview.data} onSaved={onSaved} />
        )}
      </div>
    </>
  );
}

function CaptureFields({ code, preview, onSaved }: { code: string; preview: CapturePreview; onSaved: (s: SavedCapture) => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm<FormValues>();
  const [existing, setExisting] = useState(preview.existing);
  const [duplicate, setDuplicate] = useState<{ id: number; detail: string } | null>(null);
  const mode = Form.useWatch("mode", form) ?? (existing ? "existing" : "new");
  const withPinpoint = Form.useWatch("withPinpoint", form) ?? true;
  const claim = Form.useWatch("claim", form);

  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const args = useQuery({
    queryKey: ["arguments", code, claim],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments?claim=${encodeURIComponent(claim!)}`),
    enabled: !!claim,
  });

  const f = preview.reference.fields;
  const initialValues: FormValues = {
    mode: existing ? "existing" : "new",
    authority: {
      style_of_cause: preview.style_of_cause || f.style_of_cause,
      neutral_citation: f.neutral_citation,
      reporter_citation: "",
      court: f.court,
      year: f.year,
      jurisdiction: f.jurisdiction,
      url: f.url || preview.source_url,
      language: f.language,
      canlii_db: f.canlii_db,
      canlii_case_id: f.canlii_case_id,
      source: f.source,
      docket_number: "",
      decision_date: "",
    },
    withPinpoint: true,
    pinpoint: {
      kind: "para",
      start: preview.paragraph?.start ?? "",
      end: preview.paragraph?.end && preview.paragraph.end !== preview.paragraph.start ? preview.paragraph.end : "",
      proposition: "",
      quote: preview.quote,
    },
    role: "supporting",
  };

  const save = useMutation({
    mutationFn: (v: FormValues) => {
      const body: CaptureIn = {};
      if (v.mode === "existing" && existing) body.authority_id = existing.id;
      else {
        const a: Record<string, unknown> = { ...v.authority, decision_date: v.authority.decision_date || null };
        for (const k of ["neutral_citation", "reporter_citation", "court", "jurisdiction", "url", "language", "canlii_db", "canlii_case_id", "docket_number"])
          a[k] = a[k] ?? "";
        if (!a.source) delete a.source;
        body.authority = a;
      }
      if (v.withPinpoint) {
        body.pinpoint = {
          kind: v.pinpoint.kind,
          start: (v.pinpoint.start ?? "").trim(),
          end: (v.pinpoint.end ?? "").trim(),
          proposition: (v.pinpoint.proposition ?? "").trim(),
          quote: (v.pinpoint.quote ?? "").trim(),
        };
        if (v.claim || v.argument_id) body.attach = { ...(v.argument_id ? { argument_id: v.argument_id } : { claim: v.claim }), role: v.role };
      }
      const note = (v.case_note ?? "").trim();
      if (note) body.case_note = note;
      return capture(code, body);
    },
    onSuccess: (r, v) => {
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["authority", code] });
      qc.invalidateQueries({ queryKey: ["arguments", code] });
      qc.invalidateQueries({ queryKey: ["brief", code] });
      const a = r.authority;
      const pin = a.pinpoints.find((p) => p.id === r.pinpoint_id);
      const use = pin?.uses.find((u) => u.id === r.use_id);
      message.success("Saved");
      onSaved({
        code,
        authorityId: a.id,
        styleOfCause: a.style_of_cause,
        citation: a.neutral_citation || a.reporter_citation || a.citation,
        pinpointLabel: pin?.label ?? null,
        attachedTo: r.use_id
          ? {
              claim: use?.claim ?? v.claim ?? null,
              argument: use?.argument ? { id: use.argument.id, title: use.argument.title } : null,
            }
          : null,
        noteSaved: !!(v.case_note ?? "").trim(),
      });
    },
    onError: (e: Error) => {
      const id = duplicateOf(e);
      if (id) setDuplicate({ id, detail: e.message });
      else message.error(e.message);
    },
  });

  const citation = (a: { neutral_citation: string; reporter_citation: string; citation: string }) =>
    a.neutral_citation || a.reporter_citation || a.citation;

  return (
    <Form<FormValues>
      form={form}
      layout="vertical"
      className="u5-form cap-form"
      initialValues={initialValues}
      onFinish={(v) => save.mutate(v)}
    >
      <PanelSection title="Authority">
        {preview.reference.message && mode === "new" && <div className="cap-fine">{preview.reference.message}</div>}
        {existing && (
          <div className="au-paste-result" role="status">
            <div className="u5-flag">
              <span className="dot u5-dot-ok" aria-hidden />
              Already saved:{" "}
              <RefLink to={authorityUrl(code, existing.id)} title="Open the saved authority">
                <i>{existing.style_of_cause}</i> <span className="mono">{citation(existing)}</span>
              </RefLink>
            </div>
          </div>
        )}
        {existing && (
          <Form.Item name="mode" label="Save to">
            <Segmented
              aria-label="Save to"
              options={[
                { value: "existing", label: "Already saved — add to it" },
                { value: "new", label: "A different decision" },
              ]}
            />
          </Form.Item>
        )}
        {mode === "new" && <AuthorityFields urlDerived={preview.reference.url_derived} />}
        {duplicate && (
          <div className="au-paste-result" role="alert">
            <div className="u5-flag">
              <span className="dot u5-dot-warn" aria-hidden />
              {duplicate.detail || "This authority is already saved."}
            </div>
            <RefLink to={authorityUrl(code, duplicate.id)} title="Open the saved authority">
              Open the saved authority
            </RefLink>{" "}
            <Button
              size="small"
              type="link"
              className="au-inline-btn"
              onClick={() => {
                api<CapturePreview["existing"]>(`proceedings/${code}/authorities/${duplicate.id}`)
                  .then((a) => {
                    setExisting(a);
                    form.setFieldValue("mode", "existing");
                    setDuplicate(null);
                  })
                  .catch((e: Error) => message.error(e.message));
              }}
            >
              Add to it instead
            </Button>
          </div>
        )}
      </PanelSection>

      <PanelSection title="Pinpoint">
        <Form.Item name="withPinpoint" valuePropName="checked" style={{ marginBottom: 4 }}>
          <Checkbox>Save a pinpoint for this passage</Checkbox>
        </Form.Item>
        {withPinpoint && (
          <>
            <div className="cap-row">
              <Form.Item name={["pinpoint", "kind"]} label="By">
                <Segmented aria-label="Pinpoint by" options={[{ value: "para", label: "Paragraph" }, { value: "page", label: "Page" }]} />
              </Form.Item>
              <Form.Item name={["pinpoint", "start"]} label="From" rules={[{ required: true, message: "Required" }]}>
                <Input style={{ width: 90 }} />
              </Form.Item>
              <Form.Item name={["pinpoint", "end"]} label="To (optional)">
                <Input style={{ width: 90 }} />
              </Form.Item>
            </div>
            {!preview.paragraph && <div className="cap-fine">No paragraph number found at the start of the highlighted text.</div>}
            <Form.Item
              name={["pinpoint", "proposition"]}
              label="What does this passage stand for, in your words?"
              rules={[{ required: true, whitespace: true, message: "Say what the passage stands for before saving" }]}
            >
              <Input.TextArea autoFocus autoSize={{ minRows: 2, maxRows: 8 }} />
            </Form.Item>
            <Form.Item
              name={["pinpoint", "quote"]}
              label="Quotation (optional)"
              extra={preview.quote_truncated ? "Shortened to 1000 characters; the full text is on the right." : undefined}
            >
              <Input.TextArea autoSize={{ minRows: 2, maxRows: 10 }} maxLength={1000} />
            </Form.Item>
          </>
        )}
      </PanelSection>

      <PanelSection title="Notes for this case">
        <div className="au-sub">
          Only visible in <span className="mono">{code}</span>
        </div>
        <Form.Item name="case_note">
          <Input.TextArea aria-label={`Note for ${code}`} placeholder={`A note only ${code} will see (optional)`} autoSize={{ minRows: 2, maxRows: 10 }} maxLength={20000} />
        </Form.Item>
      </PanelSection>

      {withPinpoint && (
        <PanelSection title="Pin to argument" defaultOpen={false}>
          <div className="cap-fine">Optional. Cite the pinpoint on an allegation, or on one of its arguments, now.</div>
          <Form.Item name="claim" label="Allegation">
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="None"
              loading={claims.isPending}
              onChange={() => form.setFieldValue("argument_id", undefined)}
              options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
            />
          </Form.Item>
          <Form.Item name="argument_id" label="Argument (otherwise the allegation itself)">
            <Select
              allowClear
              disabled={!claim}
              placeholder="None"
              loading={!!claim && args.isPending}
              options={(args.data ?? []).map((x) => ({ value: x.id, label: `${x.side_label}: ${x.title}` }))}
            />
          </Form.Item>
          <Form.Item name="role" label="Role">
            <Select options={PINPOINT_ROLES} style={{ width: 180 }} disabled={!claim} />
          </Form.Item>
        </PanelSection>
      )}

      <div className="cap-actions">
        <Button type="primary" htmlType="submit" loading={save.isPending}>
          Save
        </Button>
        <span className="muted">Nothing is saved until you click Save.</span>
      </div>
    </Form>
  );
}

/** Fields for a new authority (the same as Arguments & law → New), prefilled from the captured page. */
function AuthorityFields({ urlDerived }: { urlDerived: boolean }) {
  const n = (k: string) => ["authority", k];
  return (
    <>
      <Form.Item name={n("canlii_db")} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={n("canlii_case_id")} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={n("source")} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={n("style_of_cause")} label="Style of cause" rules={[{ required: true, whitespace: true, message: "Required" }]}>
        <Input placeholder="Case name" />
      </Form.Item>
      <div className="cap-row">
        <Form.Item name={n("neutral_citation")} label="Neutral citation" style={{ flex: 1 }}>
          <Input placeholder="Neutral citation" />
        </Form.Item>
        <Form.Item name={n("reporter_citation")} label="Reporter citation" style={{ flex: 1 }}>
          <Input placeholder="Reported citation" />
        </Form.Item>
      </div>
      <div className="cap-row">
        <Form.Item name={n("court")} label="Court" style={{ flex: 1 }}>
          <Input />
        </Form.Item>
        <Form.Item name={n("year")} label="Year">
          <InputNumber min={1600} max={2200} style={{ width: 80 }} />
        </Form.Item>
        <Form.Item name={n("decision_date")} label="Decision date">
          <Input type="date" style={{ width: 140 }} />
        </Form.Item>
      </div>
      <div className="cap-row">
        <Form.Item name={n("jurisdiction")} label="Jurisdiction" style={{ flex: 1 }}>
          <Input />
        </Form.Item>
        <Form.Item name={n("docket_number")} label="Docket number" style={{ width: 140 }}>
          <Input />
        </Form.Item>
        <Form.Item name={n("language")} label="Language">
          <Select
            style={{ width: 96 }}
            options={[
              { value: "", label: "—" },
              { value: "en", label: "English" },
              { value: "fr", label: "French" },
            ]}
          />
        </Form.Item>
      </div>
      <Form.Item
        name={n("url")}
        label="Address (kept as text, never fetched)"
        extra={urlDerived ? "Built from the citation — check it opens." : undefined}
      >
        <Input />
      </Form.Item>
    </>
  );
}

// ------------------------------------------------------------------ after Save

function CaptureDone({ saved }: { saved: SavedCapture }) {
  const [closeFailed, setCloseFailed] = useState(false);
  const { code } = saved;
  return (
    <>
      <Toolbar>
        <h1 className="au-title">Saved to {code}</h1>
      </Toolbar>
      <div className="cap-body">
        <p className="u5-flag cap-done">
          <CheckOutlined aria-hidden /> Saved.
        </p>
        <PropertyList labelWidth={120}>
          <Prop label="Authority">
            <RefLink to={authorityUrl(code, saved.authorityId)} title="Open the authority">
              <i>{saved.styleOfCause}</i> <span className="mono">{saved.citation}</span>
            </RefLink>
          </Prop>
          <Prop label="Pinpoint">
            {saved.pinpointLabel ? (
              <RefLink to={authorityUrl(code, saved.authorityId)} title="Open the authority's pinpoints">
                <span className="mono">{saved.pinpointLabel}</span>
              </RefLink>
            ) : (
              <span className="muted">None</span>
            )}
          </Prop>
          <Prop label="Cited on">
            {saved.attachedTo?.argument ? (
              <RefLink to={argumentUrl(code, saved.attachedTo.argument.id)} title="Open the argument">
                {saved.attachedTo.argument.title}
              </RefLink>
            ) : saved.attachedTo?.claim ? (
              <RefLink to={`${claimUrl(code, saved.attachedTo.claim)}?tab=authorities`} title="Open the allegation">
                <span className="id">{saved.attachedTo.claim}</span>
              </RefLink>
            ) : (
              <span className="muted">Not cited yet</span>
            )}
          </Prop>
          <Prop label="Note for this case">{saved.noteSaved ? "Saved" : <span className="muted">None</span>}</Prop>
        </PropertyList>
        <div className="cap-actions">
          <Button
            onClick={() => {
              window.close();
              // Browsers only let a page close a tab that a script opened; say so when it stays open.
              window.setTimeout(() => setCloseFailed(true), 200);
            }}
          >
            Close this tab
          </Button>
        </div>
        {closeFailed && <p className="cap-fine">This tab can't be closed from the page. Close it from the browser's tab bar.</p>}
      </div>
    </>
  );
}
