import { CloudUploadOutlined, DownloadOutlined, ReloadOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Select, Table } from "antd";
import { useEffect, useState } from "react";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import {
  clearProceedingCalendarTarget,
  getProceedingCalendarTargets,
  icsExportUrl,
  listAccountCalendars,
  previewProceedingCalendar,
  setProceedingCalendarTarget,
  syncProceedingCalendar,
  type CalendarAccountItem,
  type CalendarPreviewEvent,
  type CalendarSyncResponse,
  type ExternalCalendarOption,
} from "./api";
import { courtTimeText } from "./courtTime";
import type { Working } from "./useWorking";

const SOURCE_WORDS: Record<string, string> = { court_date: "Court / trial", hearing: "Hearing" };

/** Send this case's court dates to a calendar outside the app: which one, a trial run, and what would go. */
export function CalendarSyncTab({ code, open, accounts, work, onChanged }: {
  code: string;
  open: boolean;
  accounts: CalendarAccountItem[];
  work: Working;
  onChanged: () => Promise<void>;
}) {
  const [accountId, setAccountId] = useState<number | null>(null);
  const [calendars, setCalendars] = useState<ExternalCalendarOption[]>([]);
  const [calendarId, setCalendarId] = useState("");
  const [result, setResult] = useState<CalendarSyncResponse | null>(null);
  const account = accounts.find((a) => a.id === accountId) ?? accounts[0] ?? null;

  const targets = useQuery({
    queryKey: ["calendar-targets", code],
    queryFn: () => getProceedingCalendarTargets(code),
    enabled: open && !!code,
  });
  const preview = useQuery({
    queryKey: ["calendar-preview", code, account?.id ?? null],
    queryFn: () => previewProceedingCalendar(code, account?.id),
    enabled: open && !!code,
  });
  const target = (targets.data?.targets ?? []).find((t) => account && t.account_id === account.id);
  const paused = target?.enabled === false;
  useEffect(() => setCalendarId(target?.calendar_id ?? account?.calendar_id ?? ""), [target, account]);

  const load = () => account && work.run("load-cals", async () => setCalendars((await listAccountCalendars(account.id)).calendars));
  const chosen = calendarId.trim();
  const saveForCase = () => account && chosen && work.run("save-override", async () => {
    await setProceedingCalendarTarget(code, {
      account_id: account.id,
      calendar_id: chosen,
      calendar_name: calendars.find((c) => c.id === chosen)?.name || chosen,
      enabled: true,
    });
    await onChanged();
  });
  const backToDefault = () => account && work.run("clear-override", async () => {
    await clearProceedingCalendarTarget(code, account.id);
    await onChanged();
  });
  const togglePause = () => account && work.run("toggle-pause", async () => {
    // Resuming a case that only ever used the account's calendar removes its own setting again.
    if (paused && !target?.calendar_id) await clearProceedingCalendarTarget(code, account.id);
    else
      await setProceedingCalendarTarget(code, {
        account_id: account.id,
        calendar_id: target?.calendar_id || "",
        calendar_name: target?.calendar_name || "",
        enabled: paused,
      });
    await onChanged();
  });
  const sync = (dryRun: boolean) => {
    if (!account) return;
    setResult(null);
    void work.run(dryRun ? "dry-run" : "sync", async () => {
      setResult(await syncProceedingCalendar(code, { account_id: account.id, calendar_id: chosen || undefined, dry_run: dryRun }));
      if (!dryRun) await onChanged();
    });
  };

  return (
    <div className="cal-tab">
      <p className="note">
        Only court dates and deadlines go to the calendar, one way. Evidence, correspondence, private notes and the
        chronology are never sent.
      </p>
      <div className="cal-pick">
        <label className="cal-field">
          <span>Calendar account</span>
          <Select
            aria-label="Calendar account"
            placeholder="Add an account under Calendar accounts"
            value={account?.id}
            onChange={(id) => {
              setAccountId(id);
              setCalendars([]);
              setResult(null);
            }}
            options={accounts.map((a) => ({ value: a.id, label: `${a.name} (${a.kind === "microsoft_graph" ? "Microsoft 365" : "CalDAV"})` }))}
          />
        </label>
        <div className="cal-field">
          <span>Calendar for {code} · {target ? "set for this case" : "the account's own"}</span>
          <div className="cal-buttons">
            {calendars.length > 0 ? (
              <Select
                aria-label="Calendar"
                className="cal-grow"
                showSearch
                optionFilterProp="label"
                value={calendarId || undefined}
                onChange={setCalendarId}
                placeholder="Choose a calendar"
                options={calendars.map((c) => ({
                  value: c.id,
                  label: `${c.name}${c.is_default ? " (default)" : ""}${c.can_edit ? "" : " (read-only)"}`,
                  disabled: !c.can_edit,
                }))}
              />
            ) : (
              <Input aria-label="Calendar" className="cal-grow" value={calendarId} onChange={(e) => setCalendarId(e.target.value)}
                placeholder="Load calendars to choose one" />
            )}
            <Button icon={<ReloadOutlined aria-hidden />} disabled={!account} loading={work.busy === "load-cals"} onClick={load}>
              Load calendars
            </Button>
          </div>
        </div>
      </div>

      <div className="cal-row">
        <div className="cal-buttons">
          <Button disabled={!account || !chosen} loading={work.busy === "save-override"} onClick={saveForCase}>Save as {code} calendar</Button>
          <Button href={icsExportUrl(code)} download icon={<DownloadOutlined aria-hidden />}>Download .ics</Button>
          <MoreMenu label="More for this calendar" items={[
            { key: "default", label: "Use the account's calendar", disabled: !target, reason: "This case already uses it", onSelect: () => void backToDefault() },
            { key: "pause", label: paused ? `Resume ${code} sync` : `Pause ${code} sync`, disabled: !account,
              reason: "Add a calendar account first", onSelect: () => void togglePause() },
          ]} />
        </div>
        <div className="cal-buttons">
          <Button disabled={!account || !chosen} loading={work.busy === "dry-run"} onClick={() => sync(true)}>Try without sending</Button>
          <Button type="primary" icon={<CloudUploadOutlined aria-hidden />} disabled={!account || !chosen} loading={work.busy === "sync"} onClick={() => sync(false)}>
            Sync now
          </Button>
        </div>
      </div>

      {paused && <Alert type="warning" showIcon title={`Calendar sync is paused for ${code} on "${account?.name}". "Sync all cases" skips this case until you resume it.`} />}
      {result && (
        <Alert
          type={result.errors.length > 0 ? "warning" : result.dry_run ? "info" : "success"}
          showIcon
          title={`${result.dry_run ? "Trial run, nothing sent" : "Synced"} for ${result.calendar_name || result.calendar_id}: ${result.created.length} to create, ${result.updated.length} to update, ${result.unchanged.length} unchanged, ${result.removed.length} to remove`}
          description={result.errors.length > 0 ? result.errors.map((e) => e.error).join("; ") : undefined}
        />
      )}

      <Table<CalendarPreviewEvent>
        rowKey="uid"
        loading={preview.isPending}
        pagination={{ pageSize: 8, hideOnSinglePage: true }}
        dataSource={preview.data?.events ?? []}
        locale={{ emptyText: "No scheduled court or trial dates, application hearings or order deadlines to sync yet." }}
        columns={[
          {
            title: "Date",
            dataIndex: "start_at",
            width: 170,
            render: (v: string, r) => <span className="num">{courtTimeText(v, r.timezone, r.all_day)}</span>,
          },
          { title: "Event", dataIndex: "summary" },
          { title: "Source", dataIndex: "source_kind", width: 120, render: (v: string) => SOURCE_WORDS[v] ?? "Order due" },
          {
            title: "Sync",
            dataIndex: "sync_state",
            width: 130,
            render: (v: string) => (
              <StatusChip tone={v === "synced" ? "ok" : v === "needs_update" ? "warn" : "neutral"}>
                {v === "synced" ? "Synced" : v === "needs_update" ? "Needs update" : "Not sent"}
              </StatusChip>
            ),
          },
        ]}
      />
    </div>
  );
}
