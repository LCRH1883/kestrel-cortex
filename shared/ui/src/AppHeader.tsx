import { FormOutlined, PlusOutlined } from "./icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Dropdown, Tooltip } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useMatch, useNavigate } from "react-router-dom";
import { INBOX, useImportDrawer } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { useFileDropTarget } from "@caseorg/core-web/features/evidence/fileDropTarget";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { CaseMenu } from "./cases/CaseMenu";
import { StartCaseModal } from "./cases/StartCaseModal";
import { chatsUrl } from "./links/urls";
import { ListBrowser } from "./lists/ListBrowser";
import { useNoteWindow } from "./notes/noteWindow";
import { forgetSession } from "./session/heldSession";

const LAST_PROCEEDING = "caseorg:lastProceeding";

export function rememberedProceeding(): string | null {
  try {
    return localStorage.getItem(LAST_PROCEEDING);
  } catch {
    return null;
  }
}

function remember(code: string) {
  try {
    localStorage.setItem(LAST_PROCEEDING, code);
  } catch {
    /* storage unavailable: the URL still carries the proceeding */
  }
}

/** The proceeding in the URL, else the last one used. */
export function useActiveCode(): string | undefined {
  const match = useMatch("/c/:code/*");
  return match?.params.code ?? rememberedProceeding() ?? undefined;
}

/** What the sidebar hands to its search button: the open case, every case, and the case actions. */
export type HeaderSearch = {
  code?: string;
  cases: Proceeding[];
  collapsed: boolean;
  onSwitchCase: (code: string) => void;
  onStartCase: () => void;
};

/** The top of the sidebar: the open case, search (⌘K), Add and Note. */
export function SidebarTop({ collapsed, proceedingDestination, search }: {
  collapsed: boolean;
  proceedingDestination: (next: string, pathname: string, search: string) => string;
  /** The search button (from the app, which owns the ⌘K box). */
  search?: (a: HeaderSearch) => React.ReactNode;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const openImport = useImportDrawer();
  const notes = useNoteWindow();
  const match = useMatch("/c/:code/*");
  const code = match?.params.code ?? rememberedProceeding() ?? undefined;
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const active = proceedings.data?.find((p) => p.code === code);
  const [startOpen, setStartOpen] = useState(false);
  // The Chats screen takes dropped files into its own review. Elsewhere (Mail and Correspondence included) they
  // open the Add window, which starts files dropped on a mail screen as correspondence.
  const onChats = /^\/c\/[^/]+\/chats(\/|$)/.test(location.pathname);
  const onGeneralMail = /^\/correspondence(\/|$)/.test(location.pathname);
  useFileDropTarget(
    onChats
      ? { title: "Import chats", detail: "WhatsApp, SMS or KakaoTalk exports, or Teams transcripts.",
          onFiles: (f) => navigate(chatsUrl(code!) + "?review=new", { state: { reviewFiles: f } }) }
      : null,
  );
  useEffect(() => {
    if (match?.params.code) remember(match.params.code);
  }, [match?.params.code]);

  const switchProceeding = (next: string) => navigate(proceedingDestination(next, location.pathname, location.search));
  const casePage = (page: string) => () => navigate(`/c/${encodeURIComponent(active!.code)}/case/${page}`);
  // In the collapsed sidebar the buttons show their icon; the tooltip carries the word.
  const word = (text: string) => (collapsed ? { "aria-label": text } : { children: text });

  return (
    <div className="rail-top">
      <CaseMenu cases={proceedings.data ?? []} active={active} loading={proceedings.isPending} collapsed={collapsed}
        onOpen={switchProceeding} onStart={() => setStartOpen(true)} onAll={casePage("all")} onDeleted={casePage("trash")} />
      {/* ⌘K: search the case, go to any screen, switch case or start an action. */}
      {search?.({
        code: active?.code,
        cases: proceedings.data ?? [],
        collapsed,
        onSwitchCase: switchProceeding,
        onStartCase: () => setStartOpen(true),
      })}
      <div className="rail-acts">
        {/* The one place to add things: the Add window sorts each file to evidence, correspondence or chats. */}
        <Tooltip title={collapsed ? "Add" : undefined} placement="right">
          <Button size="small" type={collapsed ? "text" : "default"} icon={<PlusOutlined />} {...word("Add")}
            onClick={() => openImport(location.pathname.startsWith("/inbox") || onGeneralMail ? INBOX : active?.code)} />
        </Tooltip>
        {/* A note beside whatever is open, already linked to it. */}
        {notes && match && active && (
          <Tooltip title={collapsed ? "Note" : "Write a note, linked to what is open"} placement={collapsed ? "right" : "bottom"}>
            <Button size="small" type={collapsed ? "text" : "default"} icon={<FormOutlined />} {...word("Note")}
              onClick={() => notes.newNote({ code: active.code })} />
          </Tooltip>
        )}
      </div>
      <StartCaseModal open={startOpen} onClose={() => setStartOpen(false)} />
    </div>
  );
}

const SYNC_MARK = { ok: "m-ok", busy: "m-running", warning: "m-warn", error: "m-err", neutral: "m-ring" } as const;

/** What the sidebar says about sync: a word and its mark. */
export type SidebarSyncState = { label: string; tone: keyof typeof SYNC_MARK };

/** Sync state in one line, handed in by the app. Null on a standalone copy: nothing shows. */
export function SidebarSync({ collapsed, state }: { collapsed: boolean; state: SidebarSyncState | null }) {
  if (!state) return null;
  const { label, tone } = state;
  return (
    <Tooltip title={`${label}. Open sync settings.`} placement="right" mouseEnterDelay={0.3}>
      <Link to="/settings/sync" className="rail-sync" aria-label={`Sync: ${label}`}>
        <span className={`dot ${SYNC_MARK[tone]}`} aria-hidden />
        {!collapsed && <span className="nav-label">{label}</span>}
      </Link>
    </Tooltip>
  );
}

/** Who is signed in, with the account menu. */
export function SidebarAccount({ username, collapsed }: { username: string; collapsed: boolean }) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const showLists = useRef<(() => void) | null>(null);

  async function signOut() {
    await api("auth/logout", { method: "POST" });
    queryClient.clear();
    forgetSession();
    navigate("/");
    await queryClient.invalidateQueries({ queryKey: ["session"] });
  }

  return (
    <>
      <Dropdown
        trigger={["click"]}
        placement="topLeft"
        menu={{
          items: [
            { key: "lists", label: "Lists on this screen" },
            { key: "settings", label: "Settings" },
            { key: "health", label: "System health" },
            { type: "divider" },
            { key: "signout", label: "Sign out" },
          ],
          onClick: ({ key }) => {
            if (key === "lists") showLists.current?.();
            if (key === "settings") navigate("/settings");
            if (key === "health") navigate("/health");
            if (key === "signout") void signOut();
          },
        }}
      >
        <button type="button" className="rail-user" aria-label={`Account: ${username}`} title={username}>
          <span className="rail-avatar" aria-hidden>{initials(username)}</span>
          {!collapsed && <span className="nav-label">{username}</span>}
        </button>
      </Dropdown>
      <ListBrowser key={location.key} showRef={showLists} />
    </>
  );
}

/** Up to two letters for the account button: "lena.halden" → "LH", "admin" → "AD". */
export function initials(name: string): string {
  const parts = name.split(/[\s._@-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return (parts[0] ?? "?").slice(0, 2).toUpperCase();
}
