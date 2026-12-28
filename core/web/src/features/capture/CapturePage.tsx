import { CheckOutlined, CopyOutlined, ExportOutlined, SendOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { App as AntApp, Button, Skeleton } from "antd";
import { useLayoutEffect, useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { duplicateOf, PINPOINT_ROLES } from "@caseorg/legal-web/features/authorities/types";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../chronology/chronology.css";
import { readCaptureFragment, type CapturedPage } from "./bookmarklet";
import { CaptureDone, type SavedCapture } from "./CaptureDone";
import { CaptureForm, type CaptureLaw } from "./CaptureForm";
import { NEW_PLACE } from "../settings/newWindow";
import "./capture.css";

/*
 * /capture[?p=CODE]#u=…&t=…&s=…   "Send to Cortex Case": what the browser button sent (page address, title,
 * highlighted text), checked by the user and saved as an authority + pinpoint (+ a note for this case).
 *
 * The fragment is read once and removed from the address bar straight away (a history *replace*), so the
 * captured text is not left in the browser's history list. It is kept in that history entry's state instead,
 * so Back/Forward and reload still show it. Nothing is saved until Save.
 */

const LAW: CaptureLaw = { roles: PINPOINT_ROLES, duplicateOf };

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

interface CaptureState {
  capture?: CapturedPage;
  saved?: SavedCapture;
}

const wordCount = (text: string) => {
  const n = text.trim().split(/\s+/).length;
  return `${n.toLocaleString()} ${n === 1 ? "word" : "words"} highlighted`;
};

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
      {proceedings.isPending && <p className="u5-hint">Loading…</p>}
      {proceedings.isError && <p className="u5-hint">Could not load your cases: {proceedings.error.message}</p>}
      <div className="cap-cases">
        {list.map((p) => (
          <ContextMenu
            key={p.code}
            label={`Actions for ${p.code}`}
            items={() => [
              {
                key: "pick",
                label: "Save to this case",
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
              className="cap-case"
              selected={p.code === code}
              disabled={!!done}
              onClick={() => pickProceeding(p.code)}
              title={<span title={p.title}>{p.title}</span>}
              secondary={<span className="mono">{p.code}</span>}
            />
          </ContextMenu>
        ))}
      </div>
      {page && (
        <PanelSection title="Captured page">
          <PropertyList labelWidth={72}>
            <Prop label="Title">{page.title || null}</Prop>
            <Prop label="Address">
              {/^https?:\/\//i.test(page.url) ? (
                <a href={page.url} target="_blank" rel="noopener noreferrer" className="cap-url" title="Open the page in your browser">
                  {page.url} <ExportOutlined aria-label={`opens in a new ${NEW_PLACE}`} />
                </a>
              ) : (
                page.url || null
              )}
            </Prop>
            <Prop label="Text">
              {page.selection ? (
                <span className="num">{wordCount(page.selection)}</span>
              ) : (
                <span className="muted">Nothing highlighted</span>
              )}
            </Prop>
          </PropertyList>
          <p className="cap-fine">Only the address, title and highlighted text were sent. The app never fetches the page.</p>
        </PanelSection>
      )}
    </>
  );

  let centre;
  if (done) {
    centre = <CaptureDone saved={done} />;
  } else if (!page) {
    centre = <NothingCaptured code={code} />;
  } else if (proceedings.isPending) {
    centre = (
      <>
        <PageHeader title="Send to Cortex Case" />
        <div className="cap-body"><Skeleton active /></div>
      </>
    );
  } else if (!code) {
    centre = (
      <>
        <PageHeader title="Send to Cortex Case" />
        <EmptyState icon={<SendOutlined />} title="No case yet">Create a case first, then use the browser button again.</EmptyState>
      </>
    );
  } else {
    centre = <CaptureForm key={code} code={code} page={page} law={LAW} onSaved={saved} onCancel={() => navigate(`/c/${code}/authorities`)} />;
  }

  return (
    <Workspace
      id="capture"
      // With nothing captured there is no case to choose.
      left={page || done ? { title: "Save to", label: "Case and captured page", content: left } : undefined}
      right={
        page
          ? { title: "Highlighted text", label: "Highlighted text", content: <HighlightedText page={page} onCopy={() => copy(page.selection, "Text")} /> }
          : undefined
      }
    >
      {centre}
    </Workspace>
  );
}

/** /capture opened without a page: what the browser button is for and how to set it up. */
function NothingCaptured({ code }: { code?: string }) {
  const navigate = useNavigate();
  return (
    <>
      <PageHeader title="Send to Cortex Case" sub="Nothing to save yet" />
      <div className="cap-none">
        <EmptyState icon={<SendOutlined />} title="Nothing was captured">
          The browser button sends a paragraph from a judgment you are reading straight to your case.
        </EmptyState>
        <ol className="cap-steps">
          <li>Add the browser button to your bookmarks</li>
          <li>Highlight a paragraph in a judgment</li>
          <li>Press the button, then choose the case here</li>
        </ol>
        {code && (
          <>
            <Button type="primary" onClick={() => navigate(`/c/${code}/authorities?button=1`)}>Set up the browser button</Button>
            <RefLink to={`/c/${code}/authorities`}>Back to Case law</RefLink>
          </>
        )}
      </div>
    </>
  );
}

function HighlightedText({ page, onCopy }: { page: CapturedPage; onCopy: () => void }) {
  if (!page.selection) return <p className="u5-hint">Nothing was highlighted. You can still save the authority.</p>;
  return (
    <div className="cap-highlight">
      <blockquote className="cap-selection">{page.selection}</blockquote>
      <Button icon={<CopyOutlined />} onClick={onCopy}>Copy text</Button>
    </div>
  );
}
