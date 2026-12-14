import { SaveOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Select, Skeleton, Space, Switch } from "antd";
import { useEffect, useId, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";

export interface ReceiptSettingsData {
  enabled?: boolean;
  cutoff_time: string;
  timezone: string;
  roll_weekends: boolean;
  updated_at: string | null;
}

const KEY = ["settings", "correspondence-receipt"] as const;

const COMMON_TIMEZONES = [
  "America/Vancouver",
  "America/Edmonton",
  "America/Winnipeg",
  "America/Toronto",
  "America/Halifax",
  "America/St_Johns",
  "America/Los_Angeles",
  "America/Denver",
  "America/Chicago",
  "America/New_York",
  "Europe/London",
  "UTC",
];

function timezoneOptions(current?: string) {
  const list = new Set<string>(COMMON_TIMEZONES);
  try {
    const local = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (local) list.add(local);
  } catch {
    /* ignore */
  }
  if (current) list.add(current);
  return [...list].map((tz) => ({ value: tz, label: tz }));
}

export function useCorrespondenceReceiptSettings(enabled = true) {
  return useQuery({
    queryKey: KEY,
    queryFn: () => api<ReceiptSettingsData>("correspondence/receipt-settings"),
    enabled,
  });
}

export function CorrespondenceReceiptCentre({
  data,
  isPending,
  error,
}: {
  data: ReceiptSettingsData | undefined;
  isPending: boolean;
  error: Error | null;
}) {
  const fid = useId();
  const { message } = AntApp.useApp();
  const qc = useQueryClient();

  const [cutoffTime, setCutoffTime] = useState("16:00");
  const [timezone, setTimezone] = useState("America/Vancouver");
  const [rollWeekends, setRollWeekends] = useState(true);

  useEffect(() => {
    if (!data) return;
    setCutoffTime(data.cutoff_time || "16:00");
    setTimezone(data.timezone || "America/Vancouver");
    setRollWeekends(Boolean(data.roll_weekends));
  }, [data]);

  const save = useMutation({
    mutationFn: () =>
      api<ReceiptSettingsData>("correspondence/receipt-settings", {
        method: "PATCH",
        body: JSON.stringify({
          cutoff_time: cutoffTime,
          timezone,
          roll_weekends: rollWeekends,
        }),
      }),
    onSuccess: (next) => {
      qc.setQueryData(KEY, next);
      void qc.invalidateQueries({ queryKey: ["correspondence"] });
      message.success("Correspondence receipt cutoff saved.");
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not save receipt cutoff settings.");
    },
  });

  if (error) return <Alert type="error" showIcon title={error.message} />;
  if (isPending || !data) return <Skeleton active paragraph={{ rows: 4 }} />;

  const dirty =
    cutoffTime !== data.cutoff_time ||
    timezone !== data.timezone ||
    rollWeekends !== Boolean(data.roll_weekends);

  return (
    <div className="settings-block">
      <h2>Correspondence deemed receipt cutoff</h2>
      <p className="settings-lead">
        When you add an email or email attachment to Case Documents (such as a pleading or formal notice), Cortex Case
        pre-fills its received date from the email&rsquo;s sent/received timestamp using this rule.
      </p>
      <div style={{ display: "flex", flexDirection: "column", gap: 14, maxWidth: 460 }}>
        <div>
          <label htmlFor={`${fid}-cutoff`} className="settings-field-label">
            Daily cutoff time (24-hour HH:MM)
          </label>
          <Input
            id={`${fid}-cutoff`}
            type="time"
            value={cutoffTime}
            onChange={(e) => setCutoffTime(e.target.value)}
            style={{ width: 160 }}
          />
          <p className="settings-note" style={{ marginTop: 4 }}>
            Emails arriving strictly before this time on a weekday are deemed received that same day. At or after this
            time rolls to the next {rollWeekends ? "weekday" : "day"}.
          </p>
        </div>

        <div>
          <label htmlFor={`${fid}-tz`} className="settings-field-label">
            Jurisdiction / court time zone
          </label>
          <Select
            id={`${fid}-tz`}
            showSearch
            style={{ width: "100%" }}
            value={timezone}
            onChange={setTimezone}
            options={timezoneOptions(timezone)}
          />
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Switch id={`${fid}-wk`} checked={rollWeekends} onChange={setRollWeekends} />
          <label htmlFor={`${fid}-wk`} style={{ fontSize: 13 }}>
            Roll weekends (Saturday / Sunday) to the next weekday (Monday)
          </label>
        </div>
        <p className="settings-note" style={{ margin: "-6px 0 0" }}>
          {rollWeekends
            ? `Weekend emails and emails at or after ${cutoffTime} (${timezone}) roll to the next weekday.`
            : `Weekend emails stay on Saturday/Sunday; emails at or after ${cutoffTime} (${timezone}) roll to the next calendar day.`}
        </p>

        <Space>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={save.isPending}
            disabled={!dirty}
            onClick={() => save.mutate()}
          >
            Save receipt rule
          </Button>
          {dirty && (
            <Button
              onClick={() => {
                setCutoffTime(data.cutoff_time);
                setTimezone(data.timezone);
                setRollWeekends(Boolean(data.roll_weekends));
              }}
            >
              Reset
            </Button>
          )}
        </Space>
      </div>
    </div>
  );
}

export function CorrespondenceReceiptRight() {
  return (
    <PanelSection title="How deemed receipt works">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          Under BC Supreme Court Civil Rules (and similar service rules), electronic delivery after{" "}
          <strong>4:00 PM</strong> on a business day — or at any time on a weekend — is deemed received on the{" "}
          <strong>next business day</strong>.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          The email&rsquo;s original header timestamp is never altered. This setting only calculates the suggested
          received date when filing an email or its attachments into Case Documents or Case Correspondence.
        </p>
        <p style={{ margin: 0 }}>
          You can always edit the pre-filled date in the Add Document drawer before saving.
        </p>
      </div>
    </PanelSection>
  );
}
