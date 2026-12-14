import { DownOutlined, LogoutOutlined, ProfileOutlined, PlusOutlined, SearchOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Dropdown, Input, Select, Space, Tag, Tooltip, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useMatch, useNavigate } from "react-router-dom";
import { INBOX, useImportDrawer } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { MailImportModal } from "@caseorg/core-web/features/correspondence/MailImportModal";
import { ChatImportModal } from "@caseorg/core-web/features/chats/import/ChatImportModal";
import { useFileDropTarget } from "@caseorg/core-web/features/evidence/fileDropTarget";
import { pillLabel, statusLabel, statusTone, toneColor } from "@caseorg/core-web/features/settings/sync";
import { useSyncStatus } from "@caseorg/core-web/features/settings/syncApi";
import { chatsUrl, chatUrl } from "./links/urls";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { proceedingLine, proceedingName } from "./cases/proceedingName";
import { StartCaseModal } from "./cases/StartCaseModal";
import { HistoryNav } from "./shell/HistoryNav";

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

export function AppHeader({ username, proceedingDestination }: {
  username: string;
  proceedingDestination: (next: string, pathname: string, search: string) => string;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const openImport = useImportDrawer();
  const match = useMatch("/c/:code/*");
  const code = match?.params.code ?? rememberedProceeding() ?? undefined;
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const active = proceedings.data?.find((p) => p.code === code);
  const [query, setQuery] = useState("");
  const [startOpen, setStartOpen] = useState(false);
  const [mailOpen, setMailOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [dropped, setDropped] = useState<File[]>([]);
  // The Chats and Correspondence screens take dropped files into their own import.
  const onChats = /^\/c\/[^/]+\/chats(\/|$)/.test(location.pathname);
  const onGeneralMail = /^\/correspondence(\/|$)/.test(location.pathname);
  const onMail = onGeneralMail || /^\/c\/[^/]+\/(correspondence|letters)(\/|$)/.test(location.pathname);
  // The general correspondence inbox belongs to no case: imports from there go to it.
  const mailCode = onGeneralMail ? "" : (active?.code ?? "");
  useFileDropTarget(
    onChats
      ? { title: "Import chats", detail: "WhatsApp, SMS or KakaoTalk exports, or Teams transcripts.",
          onFiles: (f) => navigate(chatsUrl(code!) + "?review=new", { state: { reviewFiles: f } }) }
      : onMail
        ? { title: "Import into Correspondence", detail: "Emails and letters. Correspondence is not evidence.",
            onFiles: (f) => { setDropped(f); setMailOpen(true); } }
        : null,
  );
  const searchRef = useRef<HTMLInputElement>(null);
  const syncPeer = useSyncStatus().data?.peer ?? null;
  const onSearchPage = /^\/c\/[^/]+\/search/.test(location.pathname);
  const urlQuery = onSearchPage ? new URLSearchParams(location.search).get("q") ?? "" : null;

  // On /c/:code/search?q=… the box shows the query being displayed (back/forward, links, edits on the page).
  useEffect(() => {
    if (urlQuery !== null) setQuery(urlQuery);
  }, [urlQuery]);

  useEffect(() => {
    if (match?.params.code) remember(match.params.code);
  }, [match?.params.code]);

  // ⌘K / Ctrl+K focuses search from anywhere.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function signOut() {
    await api("auth/logout", { method: "POST" });
    queryClient.clear();
    navigate("/");
    await queryClient.invalidateQueries({ queryKey: ["session"] });
  }

  function switchProceeding(next: string) {
    navigate(proceedingDestination(next, location.pathname, location.search));
  }

  function submitSearch() {
    const q = query.trim();
    if (!active || !q) return;
    const params = onSearchPage ? new URLSearchParams(location.search) : new URLSearchParams();
    params.set("q", q);
    params.delete("page");
    navigate(`/c/${active.code}/search?${params.toString()}`);
  }

  return (
    <header className="app-top">
      <Link to="/" className="app-brand">
        <img src="/favicon.svg" width={24} height={24} alt="" />
        Cortex Case
      </Link>
      <HistoryNav />
      <Select
        aria-label="Active proceeding"
        style={{ flex: "0 1 320px", minWidth: 140 }}
        popupMatchSelectWidth={false}
        loading={proceedings.isPending}
        value={active?.code}
        placeholder="Choose a case"
        onChange={switchProceeding}
        showSearch
        optionFilterProp="label"
        options={(proceedings.data ?? []).map((p) => ({
          value: p.code,
          label: proceedingLine(p),
        }))}
      />
      <Space size={2}>
        <Tooltip title="Start case">
          <Button size="small" icon={<PlusOutlined />} aria-label="Start case" onClick={() => setStartOpen(true)} />
        </Tooltip>
        {active && (
          <Tooltip title="Case page: details, parties and people">
            <Button
              size="small"
              type="text"
              icon={<ProfileOutlined />}
              aria-label="Case page"
              onClick={() => navigate(`/c/${active.code}/case`)}
            />
          </Tooltip>
        )}
      </Space>
      {active?.is_synthetic && (
        <Tooltip title="Invented demo data. You can remove it in Settings.">
          <Tag color="orange" style={{ margin: 0 }}>
            Synthetic
          </Tag>
        </Tooltip>
      )}
      <Input
        ref={(el) => {
          searchRef.current = el?.input ?? null;
        }}
        aria-label={`Quick search ${active ? proceedingName(active) : ""}`.trim()}
        prefix={<SearchOutlined />}
        suffix={<Typography.Text type="secondary" style={{ fontSize: 11 }}>⌘K</Typography.Text>}
        placeholder={`Search ${active ? proceedingName(active) : ""}: text, labels, binder locations`}
        style={{ flex: "1 1 140px", minWidth: 100, maxWidth: 480 }}
        value={query}
        disabled={!active}
        onChange={(e) => setQuery(e.target.value)}
        onPressEnter={submitSearch}
      />
      <Space size={4} style={{ marginLeft: "auto" }}>
        {/* Only on a computer connected to a server; nothing changes on a standalone copy. */}
        {syncPeer && (
          <Tooltip title={`${statusLabel(syncPeer.status)}. Open sync settings.`}>
            <Link to="/settings/sync" aria-label={`Sync: ${statusLabel(syncPeer.status)}`}>
              <Tag color={toneColor(statusTone(syncPeer.status))} style={{ margin: 0, cursor: "pointer" }}>
                {pillLabel(syncPeer.status)}
              </Tag>
            </Link>
          </Tooltip>
        )}
        {/* The one place to import: files go to a proceeding or the Inbox, mail and chats to the open proceeding. */}
        <Dropdown
          trigger={["click"]}
          menu={{
            items: [
              { key: "files", label: "Files and documents…" },
              {
                key: "mail",
                label: mailCode && active ? `Emails and letters into ${proceedingName(active)}…` : "Emails and letters…",
              },
              code && !location.pathname.startsWith("/inbox")
                ? { key: "review", label: "Review chat in Chats…" }
                : { key: "chats", label: "Import original chat into Inbox…" },
            ],
            onClick: ({ key }) => {
              if (key === "files")
                openImport(location.pathname.startsWith("/inbox") || onGeneralMail ? INBOX : active?.code);
              if (key === "mail") setMailOpen(true);
              if (key === "review" && code) navigate(chatsUrl(code) + "?review=new");
              if (key === "chats") setChatOpen(true);
            },
          }}
        >
          <Button icon={<UploadOutlined />}>
            Import <DownOutlined />
          </Button>
        </Dropdown>
        <Typography.Text type="secondary" style={{ padding: "0 4px" }}>
          {username}
        </Typography.Text>
        <Tooltip title="Sign out">
          <Button type="text" icon={<LogoutOutlined />} aria-label="Sign out" onClick={signOut} />
        </Tooltip>
      </Space>
      {(
        <MailImportModal
          code={mailCode}
          open={mailOpen}
          droppedFiles={dropped}
          onClose={() => {
            setMailOpen(false);
            setDropped([]);
          }}
        />
      )}
      <ChatImportModal
        open={chatOpen}
        droppedFiles={dropped}
        onClose={() => {
          setChatOpen(false);
          setDropped([]);
        }}
        proceeding={location.pathname.startsWith("/inbox") ? undefined : active?.code}
        onImported={(label, proceeding) => navigate(chatUrl(proceeding, label))}
      />
      <StartCaseModal open={startOpen} onClose={() => setStartOpen(false)} />
    </header>
  );
}
