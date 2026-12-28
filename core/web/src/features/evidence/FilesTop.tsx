import { FolderOutlined, TableIcon, UploadOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { ViewTabs, type ViewTab, type ViewTabsProps } from "@caseorg/ui/lists/ViewTabs";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { AddPhysicalItem } from "./AddPhysicalItem";
import { viewCount, type Coding } from "./evidenceList";
import { TrashButton } from "./EvidenceTrash";
import type { ProgressByLabel } from "./fileViews";
import { useImportDrawer } from "./ImportDrawer";
import type { SavedView } from "./savedViews";
import { useEvidenceFlagCount } from "./useEvidenceFlags";

export const IMPORTANT_TAB = "important";
export type FilesLayout = "table" | "folders";

export const savedKey = (id: number) => `saved:${id}`;

/** A saved view as a tab, with a warning when its group item is gone. */
export function savedTab(view: SavedView, all: EvidenceRow[], coding?: Coding, progress?: ProgressByLabel): ViewTab {
  const gone = view.unavailable.length > 0;
  return {
    key: savedKey(view.id), name: view.name, editable: true,
    count: viewCount(all, view.definition, coding, progress),
    label: gone ? <>{view.name} <WarningOutlined aria-label="Part of this view is no longer available" /></> : view.name,
    title: gone ? "Its group item is no longer available in this case" : undefined,
  };
}

/** The header and the one tab row of Evidence › Files, shared by the file list and the Important list. */
export function FilesTop({ code, total, narrow, builtIn, saved, layout, onLayout, ...tabs }: {
  code: string; total?: number; narrow: boolean;
  /** All files, Not read, Part-read, No date yet, then the newest uploads. */
  builtIn: ViewTab[]; saved: ViewTab[];
  layout: FilesLayout; onLayout: (layout: FilesLayout) => void;
} & Pick<ViewTabsProps, "active" | "onSelect" | "controls" | "onSaveView" | "onRename" | "onDelete" | "moreItems">) {
  const openImport = useImportDrawer();
  const important = useEvidenceFlagCount(code);
  const uploads = builtIn.findIndex((t) => t.key.startsWith("upload:"));
  const at = uploads < 0 ? builtIn.length : uploads;
  return (
    <>
      <PageHeader title="Files" sub={total === undefined ? undefined : `${total} in this case`}
        actions={<>
          {!narrow && <AddPhysicalItem code={code} />}
          <Button className="ev-add" type="primary" icon={<UploadOutlined aria-hidden />} onClick={() => openImport(code)}>Add files</Button>
        </>} />
      <PageTabs>
        <ViewTabs label={`Evidence views · ${code}`} {...tabs}
          tabs={[
            ...builtIn.slice(0, at),
            { key: IMPORTANT_TAB, label: "Important", count: important.data, title: "Files and passages with an importance rating" },
            ...builtIn.slice(at),
            ...saved,
          ]}
          trailing={<>
            <TrashButton code={code} />
            <PickMenu label="View" value={layout} onChange={onLayout} options={[
              { value: "table", label: "Table", icon: <TableIcon /> },
              { value: "folders", label: "Folders", icon: <FolderOutlined /> },
            ]} />
          </>} />
      </PageTabs>
    </>
  );
}
