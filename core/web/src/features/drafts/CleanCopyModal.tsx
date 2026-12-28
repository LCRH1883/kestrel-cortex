import { Alert, Checkbox, Modal, Radio, Space, Typography } from "antd";
import { useState, type ReactNode } from "react";

/** Accept every tracked change in a new, separate draft; this one keeps them. */
export function CleanCopyModal({
  open,
  revision,
  facts,
  afterClose,
  onClose,
  onCreate,
}: {
  open: boolean;
  revision: number;
  /** What is open in the citations. It never holds the copy back. */
  facts?: ReactNode;
  afterClose?: () => void;
  onClose: () => void;
  onCreate: (comments: "keep" | "remove") => Promise<void>;
}) {
  const [comments, setComments] = useState<"keep" | "remove">("keep");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Modal
      title={`Clean copy of revision ${revision}`}
      open={open}
      onCancel={onClose}
      afterClose={afterClose}
      okText="Create clean copy"
      okButtonProps={{ disabled: !confirm, loading: busy }}
      onOk={async () => {
        setBusy(true);
        setError(null);
        try {
          await onCreate(comments);
          onClose();
        } catch (e) {
          setError((e as Error).message);
        } finally {
          setBusy(false);
        }
      }}
      destroyOnHidden
    >
      <Typography.Paragraph>
        A clean copy is a <strong>new, separate draft</strong> in which every tracked change is accepted. This draft and
        its revisions keep their tracked changes and comments. Your choice is recorded on the copy.
      </Typography.Paragraph>
      {facts}
      <Radio.Group value={comments} onChange={(e) => setComments(e.target.value)} className="u4-clean-comments">
        <Space orientation="vertical">
          <Radio value="keep">Keep comments</Radio>
          <Radio value="remove">Remove comments</Radio>
        </Space>
      </Radio.Group>
      <Checkbox checked={confirm} onChange={(e) => setConfirm(e.target.checked)}>
        Accept all tracked changes in the copy
      </Checkbox>
      {error && <Alert type="error" title={error} className="u4-clean-error" />}
    </Modal>
  );
}
