import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Radio, Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import { DATE_STYLES, isDateStyle, setDateStyle, styleDate, type DateStyle } from "@caseorg/ui/time/zoneTime";
import { Block } from "./SettingsParts";

const KEY = ["settings", "date-format"] as const;
const SAMPLE: [number, number, number] = [2026, 12, 7];

/** Settings › Account › Date format: how this installation shows dates. Stored dates never change. */
export function DateFormatBlock() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const query = useQuery({ queryKey: KEY, queryFn: () => api<{ date_format: string }>("settings/date-format") });
  const save = useMutation({
    mutationFn: (date_format: DateStyle) =>
      api<{ date_format: string }>("settings/date-format", { method: "PATCH", body: JSON.stringify({ date_format }) }),
    onSuccess: (next) => {
      if (isDateStyle(next.date_format)) setDateStyle(next.date_format);
      client.setQueryData(KEY, next);
      void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== KEY[0] || q.queryKey[1] !== KEY[1] });
      message.success("Date format saved. Screens show dates this way from now on.");
    },
    onError: (e: Error) => message.error(e.message),
  });

  return (
    <Block title="Date format" hint="How dates are shown on every screen. Dates are stored and exported as they were.">
      {query.error ? (
        <Alert type="error" showIcon title={query.error.message} />
      ) : query.isPending ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : (
        <Radio.Group
          aria-label="Date format"
          value={query.data.date_format}
          disabled={save.isPending}
          onChange={(e) => save.mutate(e.target.value as DateStyle)}
          className="set-radios set-radios--column"
          options={DATE_STYLES.map((style) => ({
            value: style,
            label: <>{style} <span className="set-example">{styleDate(...SAMPLE, style)}</span></>,
          }))}
        />
      )}
    </Block>
  );
}
