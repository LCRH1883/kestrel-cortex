import { DeleteOutlined, DownloadOutlined, FileTextOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { copyItem, copyLinkItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import { exApi, exKeys, exportUrl } from "./api";
import type { ExportSummary } from "./types";

/** The menu of an export row: show it, download its files, copy, delete (the right panel's own actions). */
export function useExportMenu(
  code: string,
  params: URLSearchParams,
  onSelect: (r: ExportSummary) => void,
  onDeleted: (r: ExportSummary) => void,
) {
  const kit = useMenuKit();
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: (r: ExportSummary) => exApi.remove(code, r.local_id),
    onSuccess: (_d, r) => {
      onDeleted(r);
      qc.invalidateQueries({ queryKey: exKeys.list(code) });
    },
  });
  return (r: ExportSummary): ContextMenuItem[] => {
    const path = exportUrl(code, r.local_id, params);
    return tidy([
      { key: "show", label: "Show files and contents", icon: <FileTextOutlined />, onSelect: () => onSelect(r) },
      newTabItem(kit, path),
      { type: "divider" },
      ...r.files.map((f, i) => ({
        key: `file-${i}`,
        label: `Download ${f.name}`,
        icon: <DownloadOutlined />,
        onSelect: () => {
          const a = document.createElement("a");
          a.href = f.href;
          a.download = f.name;
          a.click();
        },
      })),
      { type: "divider" },
      copyLinkItem(kit, path),
      copyItem(kit, "copy-id", `Copy ${r.local_id}`, r.local_id),
      !!r.manifest_sha256 && copyItem(kit, "copy-hash", "Copy manifest SHA-256", r.manifest_sha256),
      { type: "divider" },
      {
        key: "delete",
        label: `Delete ${r.local_id}…`,
        icon: <DeleteOutlined />,
        danger: true,
        onSelect: () =>
          kit.confirm({
            title: `Delete ${r.local_id}?`,
            content: "The export and its files are removed. Records in the analysis are not changed.",
            okText: "Delete",
            onOk: () => remove.mutateAsync(r),
          }),
      },
    ]);
  };
}
