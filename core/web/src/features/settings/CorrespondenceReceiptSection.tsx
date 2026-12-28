import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Select, Skeleton, Switch } from "antd";
import { useEffect, useId, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { Field, SectionHead, SettingRow } from "./SettingsParts";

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
    <>
      <SectionHead
        title="Correspondence receipt"
        lead="The time of day after which an email counts as received the next day."
        how={<CorrespondenceReceiptHow />}
      />
      <div className="set-fields set-gap">
        <Field label="Daily cutoff time" htmlFor={`${fid}-cutoff`}>
          <Input id={`${fid}-cutoff`} type="time" value={cutoffTime} onChange={(e) => setCutoffTime(e.target.value)} />
        </Field>
        <Field label="Court time zone" htmlFor={`${fid}-tz`} wide>
          <Select id={`${fid}-tz`} showSearch value={timezone} onChange={setTimezone} options={timezoneOptions(timezone)} />
        </Field>
      </div>
      <div className="set-gap">
        <SettingRow
          htmlFor={`${fid}-wk`}
          label="Move weekends to the next weekday"
          hint={
            rollWeekends
              ? `Weekend emails, and emails at or after ${cutoffTime} (${timezone}), count from the next weekday. Holidays are not skipped.`
              : `Weekend emails stay on Saturday or Sunday; emails at or after ${cutoffTime} (${timezone}) count from the next day.`
          }
        >
          <span className="set-switch-word">{rollWeekends ? "On" : "Off"}</span>
          <Switch id={`${fid}-wk`} checked={rollWeekends} onChange={setRollWeekends} />
        </SettingRow>
      </div>
      <div className="settings-actions">
        <Button type="primary" loading={save.isPending} disabled={!dirty} onClick={() => save.mutate()}>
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
      </div>
    </>
  );
}

function CorrespondenceReceiptHow() {
  return (
    <>
        <p>
          When you add an email or email attachment to Case Documents (such as a pleading or formal notice), Cortex Case
          fills in its received date from the email&rsquo;s sent or received time, using this rule. Emails arriving before
          the cutoff on a weekday count as received that same day.
        </p>
        <p>
          Under BC Supreme Court Civil Rules (and similar service rules), electronic delivery after{" "}
          <strong>4:00 PM</strong> on a business day — or at any time on a weekend — is deemed received on the{" "}
          <strong>next business day</strong>.
        </p>
        <p>
          The email&rsquo;s original header timestamp is never altered. This setting only calculates the suggested
          received date when filing an email or its attachments into Case Documents or Case Correspondence.
        </p>
        <p>
          You can always edit the pre-filled date in the Add Document drawer before saving.
        </p>
      </>
  );
}
