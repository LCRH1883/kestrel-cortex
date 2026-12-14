import { Checkbox, Form } from "antd";
import { useEffect, useRef } from "react";
import { nextSentFolders, type MailFolderRow } from "./mailFolderOptions";

/**
 * "Sent mail" tick boxes for the selected folders of a mail account. Mail synced from a ticked folder is recorded
 * as sent by you. A selected folder named Sent / Sent Items is ticked for you; folders taken out of the selection are
 * unticked. Mount it with a key per account so an edit starts fresh.
 */
export function SentFoldersField({ folders, options, graph }: {
  folders: MailFolderRow[];
  options: { value: string; label: string }[];
  graph: boolean;
}) {
  const form = Form.useFormInstance();
  const allowed: string[] = Form.useWatch("allowed_folders", form) ?? [];
  const sent: string[] = Form.useWatch("sent_folders", form) ?? [];
  const seen = useRef<Set<string> | null>(null);

  useEffect(() => {
    if (seen.current === null) {
      if (!allowed.length) return;
      // An account that already has sent folders keeps its choices; one without gets its Sent folder ticked.
      seen.current = new Set(sent.length ? allowed : []);
    }
    const next = nextSentFolders(allowed, sent, folders, graph, seen.current);
    if (next.length !== sent.length || next.some((ref, i) => ref !== sent[i])) form.setFieldValue("sent_folders", next);
  }, [allowed, sent, folders, graph, form]);

  const labels = new Map(options.map((o) => [o.value, o.label]));
  return (
    <Form.Item
      name="sent_folders"
      label="Sent mail"
      hidden={!allowed.length}
      tooltip="Mail in a ticked folder was sent by you. It is shown as Sent, and court documents made from it are dated the day you sent it."
      style={{ marginBottom: 6 }}
    >
      <Checkbox.Group
        style={{ display: "flex", flexDirection: "column", gap: 2 }}
        options={allowed.map((ref) => ({ value: ref, label: labels.get(ref) ?? ref }))}
      />
    </Form.Item>
  );
}
