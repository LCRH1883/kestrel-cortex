import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useState, type ThHTMLAttributes } from "react";
import { api } from "@caseorg/api-client/api";
import { ColumnResizeHandle } from "@caseorg/ui/shell/ColumnResizeHandle";
import "./inboxColumns.css";

const WIDTHS_ENDPOINT = "correspondence/inbox-columns";
const WIDTHS_QUERY = ["correspondence-inbox-columns"] as const;
export const INBOX_SELECTION_WIDTH = 32;

const COLUMN_WIDTHS = {
  from: { width: 174, min: 86 },
  subject: { width: 330, min: 112 },
  sent: { width: 114, min: 80 },
  label: { width: 100, min: 76 },
  kind: { width: 74, min: 60 },
  status: { width: 142, min: 78 },
  proceedings: { width: 114, min: 78 },
  flags: { width: 64, min: 56 },
  added: { width: 114, min: 80 },
} as const;
const MAX_WIDTH = 1200;

type DataColumn = keyof typeof COLUMN_WIDTHS;
type Widths = Record<DataColumn, number>;
type ResizeProps = Parameters<typeof ColumnResizeHandle>[0];

function resolveWidths(saved: Partial<Widths>): Widths {
  return Object.fromEntries(Object.entries(COLUMN_WIDTHS).map(([key, spec]) => {
    const width = saved[key as DataColumn];
    return [key, typeof width === "number" && Number.isFinite(width)
      ? Math.round(Math.min(MAX_WIDTH, Math.max(spec.min, width))) : spec.width];
  })) as Widths;
}

export function useInboxColumns(enabled: boolean) {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Partial<Widths>>({});
  const saved = useQuery({
    queryKey: WIDTHS_QUERY,
    queryFn: () => api<{ widths: Partial<Widths> }>(WIDTHS_ENDPOINT),
    enabled,
    staleTime: Infinity,
  });
  const save = useMutation({
    scope: { id: WIDTHS_ENDPOINT },
    mutationFn: (change: { column: DataColumn; width: number }) => api<{ widths: Partial<Widths> }>(WIDTHS_ENDPOINT, {
      method: "PATCH",
      body: JSON.stringify(change),
    }),
    onSuccess: (prefs) => queryClient.setQueryData(WIDTHS_QUERY, prefs),
    onError: () => message.error("Could not save the column width. Resize again to retry."),
  });
  const widths = resolveWidths({ ...saved.data?.widths, ...draft });

  function update(column: DataColumn, width: number, commit: boolean) {
    setDraft((previous) => previous[column] === width ? previous : { ...previous, [column]: width });
    if (commit) save.mutate({ column, width });
  }

  return {
    scrollWidth: enabled ? INBOX_SELECTION_WIDTH + Object.values(widths).reduce((sum, width) => sum + width, 0) : 700,
    column(key: DataColumn, label: string) {
      if (!enabled) return {};
      const spec = COLUMN_WIDTHS[key];
      return {
        width: widths[key],
        onHeaderCell: () => ({
          className: "inbox-resizable-column",
          inboxResize: {
            label, width: widths[key], min: spec.min, max: MAX_WIDTH, defaultWidth: spec.width,
            onResize: (width, commit) => update(key, width, commit),
          } satisfies ResizeProps,
        }),
      };
    },
  };
}

export function InboxColumnHeader({ children, inboxResize, ...props }: ThHTMLAttributes<HTMLTableCellElement> & {
  inboxResize?: ResizeProps;
}) {
  return (
    <th {...props}>
      {children}
      {inboxResize && <ColumnResizeHandle {...inboxResize} className="inbox-column-resize-handle" />}
    </th>
  );
}
