import { CloudDownloadOutlined, FolderOpenOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, InputNumber, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import type { ArchivedRow, ImportResponse, MailAccountRow, PreviewResponse } from "./mailAccountTypes";
import { MailLedger, MailMessages } from "./MailMessages";
import { mailFolderOptions } from "./mailFolderOptions";
import { mailSyncRunsKey, useMailSyncRuns, type MailSyncRun } from "./mailSyncRuns";
import { useMailFolders } from "./useMailFolders";

const INBOX = "__inbox__";

/**
 * The selected account: sync its folders, look at messages before importing them, and what was archived before.
 * Mount it with a key per selection, so choosing an account again starts fresh.
 */
export function MailPreview({ code, account: activeAccount, onClose, setError, setNotice }: {
  code: string;
  account: MailAccountRow;
  onClose: () => void;
  setError: (text?: string) => void;
  setNotice: (text?: string) => void;
}) {
  const queryClient = useQueryClient();
  const [folder, setFolder] = useState(activeAccount.allowed_folders[0] || (activeAccount.kind === "imap" ? activeAccount.default_folder : ""));
  const [sharedMailbox, setSharedMailbox] = useState(activeAccount.shared_mailbox || "");
  const [filterTags, setFilterTags] = useState<string[]>(activeAccount.required_tags || []);
  const [tagMatchMode, setTagMatchMode] = useState<"any" | "all">(activeAccount.tag_match_mode || "any");
  const [query, setQuery] = useState("");
  const [since, setSince] = useState("");
  const [hideArchived, setHideArchived] = useState(true);
  const [limit, setLimit] = useState(50);
  const [targetProceeding, setTargetProceeding] = useState(code || INBOX);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [importResult, setImportResult] = useState<ImportResponse | null>(null);
  const [showArchivedLedger, setShowArchivedLedger] = useState(false);
  const [archivedRows, setArchivedRows] = useState<ArchivedRow[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const mailSyncRuns = useMailSyncRuns(true);
  const syncRun = mailSyncRuns.data?.results.find((run) => run.account_id === activeAccount.id);
  useEffect(() => {
    if (syncRun) {
      void queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"], exact: true });
      void queryClient.invalidateQueries({ queryKey: ["inbox"] });
    }
  }, [queryClient, syncRun]);
  const previewFolders = useMailFolders(activeAccount, sharedMailbox.trim(), true);
  const folders = previewFolders.data?.folders ?? [];

  async function handleToggleArchivedLedger() {
    if (showArchivedLedger) {
      setShowArchivedLedger(false);
      return;
    }
    setBusy("archived");
    setError(undefined);
    try {
      const res = await api<{ items: ArchivedRow[] }>(`correspondence/accounts/${activeAccount.id}/archived?limit=100`);
      setArchivedRows(res.items);
      setShowArchivedLedger(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleSyncAllowedFolders() {
    setBusy("sync-all");
    setError(undefined);
    setNotice(undefined);
    try {
      if (activeAccount.kind === "microsoft_graph") {
        const run = await api<MailSyncRun>(`correspondence/accounts/${activeAccount.id}/sync`, {
          method: "POST",
          body: JSON.stringify({ shared_mailbox: sharedMailbox.trim(), since: since.trim() }),
        });
        await queryClient.cancelQueries({ queryKey: mailSyncRunsKey });
        queryClient.setQueryData<{ results: MailSyncRun[] }>(mailSyncRunsKey, (previous) => ({
          results: [run, ...(previous?.results ?? []).filter((row) => row.account_id !== activeAccount.id)],
        }));
        return;
      }
      const endpoint = code && activeAccount.kind === "imap"
        ? `proceedings/${encodeURIComponent(code)}/correspondence/accounts/${activeAccount.id}/sync-all`
        : `correspondence/accounts/${activeAccount.id}/sync-all`;
      const res = await api<{
        folders_synced: number;
        imported_count: number;
        skipped_count: number;
        filtered_out_count: number;
        archived_hidden_count: number;
        error_count: number;
        folders: { folder: string; errors: { detail: string }[] }[];
      }>(endpoint, {
        method: "POST",
        body: JSON.stringify({
          shared_mailbox: sharedMailbox.trim(),
          since: since.trim(),
        }),
      });
      if (res.error_count) setError(res.folders.flatMap((row) => row.errors.map((e) => e.detail)).join(" "));
      setNotice(
        `Archive sync across ${res.folders_synced} folder(s): ${res.imported_count} imported, ` +
          `${res.archived_hidden_count + res.skipped_count} already archived` +
          (res.filtered_out_count ? `, ${res.filtered_out_count} filtered out` : "") +
          (res.error_count ? `, ${res.error_count} error(s)` : "") +
          ".",
      );
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handlePreview(cursor = "") {
    setBusy("preview");
    setError(undefined);
    setImportResult(null);
    setSelectedIds([]);
    try {
      const res = await api<PreviewResponse>(`correspondence/accounts/${activeAccount.id}/preview`, {
        method: "POST",
        body: JSON.stringify({
          folder: folder.trim() || activeAccount.default_folder,
          shared_mailbox: sharedMailbox.trim(),
          query: query.trim(),
          since: since.trim(),
          tags: filterTags,
          tag_match_mode: tagMatchMode,
          hide_archived: hideArchived,
          limit,
          cursor,
        }),
      });
      setPreview(res);
      setFolder(res.folder);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleImport() {
    if (selectedIds.length === 0) return;
    setBusy("import");
    setError(undefined);
    try {
      const destination = activeAccount.kind === "imap" ? targetProceeding : INBOX;
      const endpoint =
        destination && destination !== INBOX
          ? `proceedings/${encodeURIComponent(destination)}/correspondence/accounts/${activeAccount.id}/import`
          : `correspondence/accounts/${activeAccount.id}/import`;
      const res = await api<ImportResponse>(endpoint, {
        method: "POST",
        body: JSON.stringify({
          folder: preview?.folder || folder.trim() || activeAccount.default_folder,
          shared_mailbox: sharedMailbox.trim(),
          tags: filterTags,
          tag_match_mode: tagMatchMode,
          remote_ids: selectedIds,
        }),
      });
      setImportResult(res);
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const folderOptions = mailFolderOptions(folders, activeAccount.allowed_folders, activeAccount.kind === "microsoft_graph", false);
  function folderPath(reference: string) {
    if (activeAccount.kind !== "microsoft_graph") return reference;
    const prefix = activeAccount.shared_mailbox ? `${activeAccount.shared_mailbox}:` : "";
    const id = (reference.startsWith(prefix) ? reference.slice(prefix.length) : reference).replace(/^id:/, "");
    return folders.find((entry) => entry.id === id)?.path ?? "Outlook folder";
  }

  return (
    <section className="mail-preview">
        <div className="mail-head">
          <h3>Preview messages — {activeAccount.name}</h3>
          <div className="mail-line">
            <Button
              icon={<FolderOpenOutlined />}
              loading={previewFolders.isFetching}
              onClick={() => void previewFolders.refetch()}
            >
              Load folders
            </Button>
            <Button
              loading={busy === "archived"}
              onClick={() => handleToggleArchivedLedger()}
            >
              {showArchivedLedger ? "Hide archive ledger" : `Archive ledger (${activeAccount.archived_count ?? 0})`}
            </Button>
            <Button
              icon={<CloudDownloadOutlined />}
              loading={busy === "sync-all"}
              disabled={activeAccount.kind === "microsoft_graph" &&
                (!activeAccount.allowed_folders.length || syncRun?.status === "running")}
              onClick={() => handleSyncAllowedFolders()}
            >
              {activeAccount.kind === "microsoft_graph" ? "Sync selected folders" : "Sync allowed folders"}
            </Button>
          </div>
        </div>
        {syncRun && (
          <Alert
            showIcon
            type={syncRun.status === "failed" ? "warning" : syncRun.status === "complete" ? "success" : "info"}
            title={syncRun.status === "running" ? "Outlook sync is running" : syncRun.status === "failed" ? "Outlook sync needs attention" : "Outlook sync complete"}
            description={
              <>
                <div>{syncRun.folders_done} of {syncRun.folder_count} folders finished · {syncRun.imported_count} messages imported · {syncRun.skipped_count} already archived</div>
                {syncRun.filtered_out_count > 0 && <div>{syncRun.filtered_out_count} messages excluded by tag filters</div>}
                {syncRun.errors.length > 0 && <div>{Array.from(new Set(syncRun.errors)).join(" ")}</div>}
                <RefLink to="/correspondence/inbox" onClick={onClose}>Open Inbox → Mail</RefLink>
              </>
            }
          />
        )}
        {previewFolders.isError && <Alert type="error" showIcon title={previewFolders.error.message} />}
        {activeAccount.sync_states.map((state) => {
          const displayName = folderPath(state.folder);
          return state.last_error ? (
            <Alert key={state.folder} type="warning" title={displayName} description={state.last_error} />
          ) : state.last_synced_at ? (
            <p key={state.folder} className="mail-quiet">
              {displayName} · Last synced {formatDateTime(state.last_synced_at)}
            </p>
          ) : null;
        })}
        {showArchivedLedger && <MailLedger rows={archivedRows} folderPath={folderPath} />}
        <div className="mail-line">
          {folderOptions.length > 0 || activeAccount.kind === "microsoft_graph" ? (
            <Select aria-label="Folder"
              showSearch={{ optionFilterProp: "label" }}
              className="mail-w-l"
              placeholder="Select folder"
              value={folder || undefined}
              onChange={(v) => setFolder(v)}
              options={folderOptions}
            />
          ) : (
            <Input
              className="mail-w-m"
              placeholder="Folder"
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
            />
          )}
          {activeAccount.kind === "imap" && <Input
            className="mail-w-l"
            placeholder="Shared prefix (optional)"
            value={sharedMailbox}
            onChange={(e) => setSharedMailbox(e.target.value)}
          />}
          <Input
            className="mail-w-l"
            placeholder={activeAccount.kind === "microsoft_graph" ? "Search subject, sender or body" : "Search query (optional)"}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <Input
            className="mail-w-m"
            placeholder="Since YYYY-MM-DD"
            value={since}
            onChange={(e) => setSince(e.target.value)}
          />
          <InputNumber
            min={1}
            max={100}
            value={limit}
            onChange={(v) => setLimit(v ?? 50)}
            className="mail-w-s"
            aria-label="Preview limit"
          />
        </div>
        <div className="mail-line">
          <Select aria-label="Filter by tags (Outlook categories / IMAP keywords)"
            mode="tags"
            tokenSeparators={[","]}
            className="mail-grow"
            placeholder="Filter by tags (Outlook categories / IMAP keywords)"
            value={filterTags}
            onChange={(vals) => setFilterTags(vals)}
          />
          <Select aria-label="Match any or all tags"
            className="mail-w-m"
            value={tagMatchMode}
            onChange={(v) => setTagMatchMode(v)}
            options={[
              { value: "any", label: "Any tag" },
              { value: "all", label: "All tags" },
            ]}
          />
          <Checkbox checked={hideArchived} onChange={(e) => setHideArchived(e.target.checked)}>
            Hide already archived
          </Checkbox>
          <Button
            icon={<SearchOutlined />}
            loading={busy === "preview"}
            disabled={activeAccount.kind === "microsoft_graph" && !folder}
            onClick={() => handlePreview()}
          >
            Preview messages
          </Button>
        </div>

        {preview && (preview.archived_hidden_count ?? 0) > 0 && (
          <p className="mail-quiet">
            {preview.archived_hidden_count} previously archived message(s) hidden (never refetched).
          </p>
        )}

        {preview?.uidvalidity_changed && (
          <Alert
            type="warning"
            showIcon
            title="IMAP UIDVALIDITY changed"
            description="The mail server reset UIDs for this folder. The local cursor was safely reset."
          />
        )}

        {preview && (
          <>
            <MailMessages messages={preview.messages} selectedIds={selectedIds} onSelect={setSelectedIds} />
            <div className="mail-head">
              {activeAccount.kind === "microsoft_graph" ? (
                <RefLink to="/correspondence/inbox" onClick={onClose}>Inbox → Mail</RefLink>
              ) : (
                <div className="mail-line">
                  <span className="mail-quiet">Import into</span>
                  <Select aria-label="Import into"
                    className="mail-w-l"
                    value={targetProceeding}
                    onChange={setTargetProceeding}
                    options={[
                      ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })),
                      { value: INBOX, label: "Inbox — decide later" },
                    ]}
                  />
                </div>
              )}
              <div className="mail-line">
                {preview.next_cursor && (
                  <Button loading={busy === "preview"}
                    onClick={() => handlePreview(preview.next_cursor)}>
                    Next results
                  </Button>
                )}
                {preview.messages.some((m) => !m.already_archived) && (() => {
                  const selectableIds = preview.messages
                    .filter((m) => !m.already_archived)
                    .map((m) => m.remote_id);
                  const allSelected =
                    selectableIds.length > 0 && selectedIds.length === selectableIds.length;
                  return (
                    <Button
                      onClick={() => setSelectedIds(allSelected ? [] : selectableIds)}
                    >
                      {allSelected
                        ? "Clear selection"
                        : `Select this page (${selectableIds.length})`}
                    </Button>
                  );
                })()}
                <Button
                  type="primary"
                  icon={<CloudDownloadOutlined />}
                  disabled={selectedIds.length === 0}
                  loading={busy === "import"}
                  onClick={handleImport}
                >
                  Import selected ({selectedIds.length})
                </Button>
              </div>
            </div>
          </>
        )}

        {importResult && (
          <Alert
            type={importResult.errors.length || importResult.filtered_out.length ? "warning" : "success"}
            showIcon
            title={`Imported ${importResult.imported.length}, skipped ${importResult.skipped.length} duplicate(s)${
              importResult.filtered_out.length
                ? `, filtered out ${importResult.filtered_out.length} without required tag(s)`
                : ""
            }${importResult.errors.length ? `, ${importResult.errors.length} error(s)` : ""}`}
            description={
              importResult.imported.length > 0
                ? `Labels: ${importResult.imported.map((r) => r.label).join(", ")}`
                : undefined
            }
          />
        )}
    </section>
  );
}
