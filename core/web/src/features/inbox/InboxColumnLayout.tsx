import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useState, type ThHTMLAttributes } from "react";
import { api } from "@caseorg/api-client/api";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { ColumnResizeHandle } from "@caseorg/ui/shell/ColumnResizeHandle";
import { fitInboxColumns, inboxColumnWidths, MAX_WIDTH, type DataColumn, type Widths } from "./inboxColumnWidths";
import "./inboxColumns.css";

const WIDTHS_ENDPOINT = "correspondence/inbox-columns";
const WIDTHS_QUERY = ["correspondence-inbox-columns"] as const;
const FILE_WIDTHS_SETTING = "InboxPage:fileColumnWidths";
type ResizeProps = Parameters<typeof ColumnResizeHandle>[0];

export function useInboxColumns(correspondence: boolean) {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [mailDraft, setMailDraft] = useState<Widths>({});
  const [fileDraft, setFileDraft] = useState<Widths>({});
  const [fileWidths, setFileWidths] = useListSetting<Widths>(FILE_WIDTHS_SETTING, {});
  const saved = useQuery({
    queryKey: WIDTHS_QUERY,
    queryFn: () => api<{ widths: Widths }>(WIDTHS_ENDPOINT),
    enabled: correspondence,
    staleTime: Infinity,
  });
  const save = useMutation({
    scope: { id: WIDTHS_ENDPOINT },
    mutationFn: (change: { column: DataColumn; width: number }) => api<{ widths: Widths }>(WIDTHS_ENDPOINT, {
      method: "PATCH",
      body: JSON.stringify(change),
    }),
    onSuccess: (prefs) => queryClient.setQueryData(WIDTHS_QUERY, prefs),
    onError: () => message.error("Could not save the column width. Resize again to retry."),
  });
  const persisted = correspondence ? saved.data?.widths : fileWidths;
  const chosen = { ...persisted, ...(correspondence ? mailDraft : fileDraft) };
  const { specs, widths } = inboxColumnWidths(correspondence, chosen);

  function update(column: DataColumn, width: number, commit: boolean) {
    if (correspondence) {
      setMailDraft((previous) => previous[column] === width ? previous : { ...previous, [column]: width });
      if (commit) save.mutate({ column, width });
    } else if (commit) {
      setFileWidths((previous) => ({ ...previous, [column]: width }));
      setFileDraft({});
    } else {
      setFileDraft({ [column]: width });
    }
  }

  return {
    fit: (keys: DataColumn[], available: number) => fitInboxColumns(correspondence, keys, chosen, available),
    column(key: DataColumn, label: string, subject: number) {
      const spec = specs[key];
      const width = key === "subject" ? subject : widths[key];
      if (!spec || width === undefined) return {};
      return {
        width,
        onHeaderCell: () => ({
          className: "inbox-resizable-column",
          inboxResize: {
            label, width, min: spec.min, max: MAX_WIDTH, defaultWidth: spec.width,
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
