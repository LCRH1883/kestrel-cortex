import { WarningOutlined } from "@caseorg/ui/icons";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageTabs } from "@caseorg/ui/shell/PageHeader";
import { Alert, App as AntApp, Input, Modal } from "antd";
import { useState, type ReactNode } from "react";
import { plural } from "../format";
import { errorText, useDeleteView, useSaveView, useTimelineViews } from "./api";
import type { TimelineView, TimelineViewInput } from "./types";

const UNSAVED = "now";

/** Saved sets of columns and options, as the page's tabs: open, save, rename, delete. */
export function SideTabs({ code, current, settings, onOpen, trailing }: {
  code: string;
  /** The open view's id. */
  current?: number;
  /** What "Save view" stores: the columns and options now on screen. */
  settings: Omit<TimelineViewInput, "title">;
  onOpen: (v: TimelineView) => void;
  trailing: ReactNode;
}) {
  const views = useTimelineViews(code);
  const save = useSaveView(code);
  const remove = useDeleteView(code);
  const { modal } = AntApp.useApp();
  // The name box: a new view, or the one being renamed.
  const [naming, setNaming] = useState<{ id?: number; title: string }>();
  const list = views.data?.views ?? [];
  const open = list.find((v) => v.id === current);
  const byKey = (key: string) => list.find((v) => String(v.id) === key);
  const title = naming?.title.trim();
  const submit = () => {
    if (!naming || !title) return;
    save.mutate(naming.id != null ? { id: naming.id, title } : { ...settings, title }, {
      onSuccess: (v) => {
        setNaming(undefined);
        if (naming.id == null) onOpen(v);
      },
    });
  };
  return <>
    <PageTabs>
      <ViewTabs label="Saved views" active={open ? String(open.id) : UNSAVED}
        tabs={[
          ...(open ? [] : [{ key: UNSAVED, label: settings.columns.length ? "Not saved" : "New view", count: null, title: "The chats and options on screen" }]),
          ...list.map((v) => ({
            key: String(v.id), name: v.title, count: null, editable: true,
            title: `${plural(v.columns.length, "chat")}${v.hidden_columns ? `, ${plural(v.hidden_columns, "chat")} no longer available` : ""}`,
            label: v.hidden_columns > 0 ? <>{v.title} <WarningOutlined aria-label={`${plural(v.hidden_columns, "chat")} no longer available`} /></> : v.title,
          })),
        ]}
        onSelect={(key) => { const v = byKey(key); if (v) onOpen(v); }}
        onSaveView={settings.columns.length ? () => setNaming({ title: "" }) : undefined}
        onRename={(key) => { const v = byKey(key); if (v) setNaming({ id: v.id, title: v.title }); }}
        onDelete={(key) => {
          const v = byKey(key);
          if (v) modal.confirm({
            title: `Delete the view “${v.title}”?`, content: "The chats are not changed.", okText: "Delete",
            okButtonProps: { danger: true }, onOk: () => remove.mutateAsync(v.id),
          });
        }}
        trailing={trailing} />
    </PageTabs>
    {(views.isError || remove.isError) && <Alert banner type="error" title={errorText(views.error ?? remove.error)} />}
    {naming && (
      <Modal open title={naming.id != null ? "Rename view" : "Save view"} okText="Save" width={420}
        okButtonProps={{ disabled: !title, loading: save.isPending }} onOk={submit} onCancel={() => { save.reset(); setNaming(undefined); }}>
        <label>Name
          <Input autoFocus maxLength={200} value={naming.title} onChange={(e) => setNaming({ ...naming, title: e.target.value })} onPressEnter={submit} />
        </label>
        {naming.id == null && <p className="muted chat-small">Keeps these columns, their order and the display options.</p>}
        {save.isError && <Alert type="error" showIcon title={errorText(save.error)} />}
      </Modal>
    )}
  </>;
}
