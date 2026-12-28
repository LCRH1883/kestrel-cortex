import type { ColumnsType } from "antd/es/table";
import { useState, type ThHTMLAttributes } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { ColumnResizeHandle } from "@caseorg/ui/shell/ColumnResizeHandle";
import { fileColumnWidth, MAX_FILE_COLUMN_WIDTH, tableWidth, TITLE_MIN_WIDTH } from "./filesTable";

export const FILE_SELECTION_WIDTH = 34;
const STORE = "EvidencePage:fileColumnWidths";
type Widths = Record<string, number>;
type ResizeProps = Parameters<typeof ColumnResizeHandle>[0];

export function useFileColumnLayout() {
  const [saved, setSaved] = useListSetting<Widths>(STORE, {});
  const [draft, setDraft] = useState<Widths>({});
  const widths = { ...saved, ...draft };

  function update(key: string, width: number, defaultWidth: number, commit: boolean) {
    if (!commit) {
      setDraft((previous) => previous[key] === width ? previous : { ...previous, [key]: width });
      return;
    }
    setSaved((previous) => {
      const next = { ...previous };
      if (width === defaultWidth) delete next[key];
      else next[key] = width;
      return next;
    });
    setDraft((previous) => {
      const next = { ...previous };
      delete next[key];
      return next;
    });
  }

  function columns(base: ColumnsType<EvidenceRow>, viewportWidth: number): ColumnsType<EvidenceRow> {
    const fallback = (c: typeof base[number]) => typeof c.width === "number" ? c.width : TITLE_MIN_WIDTH;
    const min = (key: string) => key === "title" ? 120 : 52;
    const fixed = base.filter((c) => c.key !== "title").map((c) => ({
      width: typeof c.title === "string" && c.title && typeof c.key === "string"
        ? fileColumnWidth(widths[c.key], fallback(c), min(c.key)) : c.width,
    }));
    const availableForTitle = viewportWidth - tableWidth(fixed, FILE_SELECTION_WIDTH);
    const titleDefault = fileColumnWidth(undefined, Math.max(TITLE_MIN_WIDTH, availableForTitle), min("title"));
    return [...base.map((c) => {
      const { key, title } = c;
      if (typeof key !== "string" || typeof title !== "string" || !title) return c;
      const defaultWidth = key === "title" ? titleDefault : fallback(c);
      const width = fileColumnWidth(widths[key], defaultWidth, min(key));
      return {
        ...c,
        width,
        onHeaderCell: () => ({
          className: "files-resizable-column",
          fileResize: {
            label: title, width, defaultWidth, min: min(key), max: MAX_FILE_COLUMN_WIDTH,
            onResize: (next, commit) => update(key, next, defaultWidth, commit),
          } satisfies ResizeProps,
        }),
      };
    }), {
      key: "spacer",
      onHeaderCell: () => ({ className: "files-column-spacer", "aria-hidden": true }),
      onCell: () => ({ className: "files-column-spacer", "aria-hidden": true }),
    }];
  }

  function reset() {
    setSaved({});
    setDraft({});
  }

  return { columns, reset, customized: Object.keys(widths).length > 0 };
}

export function FileColumnHeader({ children, fileResize, ...props }: ThHTMLAttributes<HTMLTableCellElement> & {
  fileResize?: ResizeProps;
}) {
  return (
    <th {...props}>
      {fileResize ? <>
        <span className="files-column-label">{children}</span>
        <ColumnResizeHandle {...fileResize} className="files-column-resize-handle" />
      </> : children}
    </th>
  );
}
