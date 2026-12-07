import { DownOutlined, EditOutlined, LogoutOutlined, PlusOutlined, SearchOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Dropdown, Input, Select, Space, Tag, Tooltip, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useMatch, useNavigate } from "react-router-dom";
import { INBOX, useImportDrawer } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { MailImportModal } from "@caseorg/core-web/features/correspondence/MailImportModal";
import { ChatImportModal } from "@caseorg/core-web/features/chats/import/ChatImportModal";
import { chatUrl } from "./links/urls";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { ProceedingModal } from "./ProceedingModal";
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

export function AppHeader({ username }: { username: string }) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const openImport = useImportDrawer();
  const match = useMatch("/c/:code/*");
  const code = match?.params.code ?? rememberedProceeding() ?? undefined;
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const active = proceedings.data?.find((p) => p.code === code);
  const [query, setQuery] = useState("");
  const [modalMode, setModalMode] = useState<"create" | "edit" | null>(null);
  const [mailOpen, setMailOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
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

  // Switching proceeding keeps you on the same kind of screen; on search it keeps the query and mode.
  function switchProceeding(next: string) {
    const section = location.pathname.match(
      /^\/c\/[^/]+\/(evidence|drafts|binders|tasks|search|ai|correspondence|chronology|authorities|legislation|analysis(?:\/[a-z-]+)?)/,
    )?.[1];
    if (section === "search") {
      const params = new URLSearchParams(location.search);
      params.delete("page"); // result pages differ between proceedings
      const qs = params.toString();
      navigate(`/c/${next}/search${qs ? `?${qs}` : ""}`);
      return;
    }
    navigate(section ? `/c/${next}/${section}` : `/c/${next}`);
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
        style={{ width: 340, minWidth: 180 }}
        popupMatchSelectWidth={false}
        loading={proceedings.isPending}
        value={active?.code}
        placeholder="Choose a proceeding"
        onChange={switchProceeding}
        options={(proceedings.data ?? []).map((p) => ({
          value: p.code,
          label: `${p.code} · ${p.title} · ${p.court_file_number}`,
        }))}
      />
      <Space size={2}>
        <Tooltip title="New proceeding">
          <Button
            size="small"
            icon={<PlusOutlined />}
            aria-label="New proceeding"
            onClick={() => setModalMode("create")}
          />
        </Tooltip>
        {active && (
          <Tooltip title="Edit proceeding">
            <Button
              size="small"
              type="text"
              icon={<EditOutlined />}
              aria-label="Edit proceeding"
              onClick={() => setModalMode("edit")}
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
        aria-label={`Quick search ${active?.code ?? ""}`.trim()}
        prefix={<SearchOutlined />}
        suffix={<Typography.Text type="secondary" style={{ fontSize: 11 }}>⌘K</Typography.Text>}
        placeholder={`Search ${active?.code ?? ""}: text, labels, binder locations`}
        style={{ flex: "1 1 200px", maxWidth: 480 }}
        value={query}
        disabled={!active}
        onChange={(e) => setQuery(e.target.value)}
        onPressEnter={submitSearch}
      />
      <Space size={4} style={{ marginLeft: "auto" }}>
        {/* The one place to import: files go to a proceeding or the Inbox, mail and chats to the open proceeding. */}
        <Dropdown
          trigger={["click"]}
          menu={{
            items: [
              { key: "files", label: "Files and documents…" },
              {
                key: "mail",
                label: active ? `Mail into ${active.code}…` : "Mail (open a proceeding first)",
                disabled: !active,
              },
              { key: "chats", label: "Chat export (WhatsApp, SMS)…" },
            ],
            onClick: ({ key }) => {
              if (key === "files") openImport(location.pathname.startsWith("/inbox") ? INBOX : active?.code);
              if (key === "mail") setMailOpen(true);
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
      {active && <MailImportModal code={active.code} open={mailOpen} onClose={() => setMailOpen(false)} />}
      <ChatImportModal
        open={chatOpen}
        onClose={() => setChatOpen(false)}
        proceeding={location.pathname.startsWith("/inbox") ? undefined : active?.code}
        onImported={(label, proceeding) => navigate(chatUrl(proceeding, label))}
      />
      <ProceedingModal
        open={modalMode !== null}
        proceeding={modalMode === "edit" ? active : null}
        onClose={() => setModalMode(null)}
      />
    </header>
  );
}
